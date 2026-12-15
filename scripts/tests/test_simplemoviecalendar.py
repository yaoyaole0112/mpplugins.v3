"""Run with the MoviePilot V3 runtime and plugins.v3 on PYTHONPATH."""
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from app.schemas.types import MediaSource, MediaType

from simplemoviecalendar import SimpleMovieCalendar
from simplemoviecalendar.auto_subscribe import streaming_movies_due, subscribe_movie


DAY = '2026-12-12'
NOW = datetime(2026, 12, 12, 2, 30, tzinfo=timezone.utc)
MOVIE = {'id': 'film', 'title_zh': '测试电影', 'year': 2026, 'imdb_id': 'tt1234567', 'douban_id': '123456'}


def release(movie_id='film', **kwargs):
    return {'movie_id': movie_id, 'date': DAY, 'kind': 'streaming', **kwargs}


class StreamingEligibilityTest(unittest.TestCase):
    def test_only_visible_due_streaming_movies_and_one_entry_per_film(self):
        movies = [MOVIE, *({'id': item} for item in (
            'future', 'yesterday', 'digital', 'physical', 'partial', 'unknown_zone', 'invalid_time', 'cross_zone',
        )), {'id': 'hidden', 'hidden': True}]
        releases = [release(), release(time='10:30', timezone='Asia/Shanghai'),
                    release('future', time='10:31'), release('yesterday', date='2026-12-11'),
                    release('digital', kind='digital'), release('physical', kind='physical'),
                    release('partial', date_precision='month'), release('hidden'),
                    release('unknown_zone', time='09:00', timezone='Invalid/Zone'),
                    release('invalid_time', time='25:00'),
                    release('cross_zone', date='2026-12-11', time='17:00', timezone='America/Los_Angeles')]
        self.assertEqual([m['id'] for m in streaming_movies_due({'movies': movies, 'releases': releases}, NOW)],
                         ['film', 'cross_zone'])

    def test_beijing_midnight_uses_the_next_day(self):
        snapshot = {'movies': [MOVIE], 'releases': [release()]}
        self.assertEqual(streaming_movies_due(snapshot, NOW.replace(day=11, hour=16, minute=0)), [MOVIE])
        self.assertEqual(streaming_movies_due(snapshot, NOW.replace(day=11, hour=15, minute=59)), [])


class HostHandoffTest(unittest.TestCase):
    def setUp(self):
        for target in ('app.chain.media.MediaChain.__init__', 'app.chain.subscribe.SubscribeChain.__init__'):
            patcher = patch(target, return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)

    @patch('app.chain.subscribe.SubscribeChain.add', autospec=True, return_value=(42, ''))
    @patch('app.chain.media.MediaChain.match_tmdbinfo', autospec=True, return_value={'id': 17})
    def test_uses_exact_identity_and_never_overrides_native_rules(self, match, add):
        authorize = Mock()
        self.assertEqual(subscribe_movie(MOVIE, authorize), (42, ''))
        self.assertEqual(match.call_args.kwargs, {'mtype': MediaType.MOVIE, 'imdbid': 'tt1234567'})
        self.assertEqual(add.call_args.kwargs, {
            'title': MOVIE['title_zh'], 'year': '2026', 'mtype': MediaType.MOVIE,
            'media_source': MediaSource.TMDB, 'media_id': '17', 'message': False,
            'exist_ok': True, '_authorize': authorize,
        })
        authorize.assert_called_once_with()

    @patch('app.chain.subscribe.SubscribeChain.add', autospec=True, return_value=(2, '订阅已存在'))
    @patch('app.chain.media.MediaChain.match_tmdbinfo', autospec=True, return_value=None)
    def test_falls_back_to_douban_but_never_to_title_search(self, match, add):
        self.assertEqual(subscribe_movie(MOVIE, Mock())[0], 2)
        self.assertEqual(add.call_args.kwargs['media_source'], MediaSource.Douban)
        self.assertEqual(add.call_args.kwargs['media_id'], '123456')
        self.assertIsNone(subscribe_movie({**MOVIE, 'douban_id': ''}, Mock())[0])
        self.assertEqual(add.call_count, 1)


class SchedulingTest(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.snapshot = {'movies': [MOVIE], 'releases': [release(), release()]}
        self.cache = Mock()
        self.cache.view.return_value = {'stale': False, 'snapshot': self.snapshot}
        patcher = patch('app.sdk.plugin._PluginBase.__init__', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        for target, value in (
            ('scheduler_sdk.add_plugin_once_job', None), ('scheduler_sdk.remove_plugin_once_job', None),
            ('CalendarCache', Mock(return_value=self.cache)), ('datetime', Mock(now=Mock(return_value=NOW))),
            ('beijing_today', Mock(return_value=DAY)),
        ):
            patcher = patch('simplemoviecalendar.' + target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def plugin(self, **config):
        plugin = SimpleMovieCalendar()
        plugin.get_data = self.state.get
        plugin.save_data = self.state.__setitem__
        plugin.init_plugin(config)
        return plugin

    @patch('simplemoviecalendar.subscribe_movie')
    def test_job_is_opt_in_and_stale_data_cannot_create_subscriptions(self, subscribe):
        plugin = self.plugin()
        self.assertEqual(len(plugin.get_service()), 1)
        plugin.auto_subscribe_today()
        self.cache.refresh.assert_not_called()
        plugin = self.plugin(auto_subscribe=True, auto_subscribe_minutes=15)
        self.assertEqual(plugin.get_service()[1]['trigger'].interval.total_seconds(), 900)
        self.cache.view.return_value['stale'] = True
        plugin.auto_subscribe_today()
        subscribe.assert_not_called()

    @patch('simplemoviecalendar.subscribe_movie', side_effect=[(None, ''), (42, '订阅已存在')])
    def test_failure_retries_and_success_survives_restart(self, subscribe):
        plugin = self.plugin(auto_subscribe=True)
        plugin.auto_subscribe_today()
        self.assertEqual(self.state, {})
        plugin.auto_subscribe_today()
        self.plugin(auto_subscribe=True).auto_subscribe_today()
        self.assertEqual(subscribe.call_count, 2)
        self.assertEqual(self.state['auto_subscribe_v1'], {'day': DAY, 'handled': ['film']})

    @patch('simplemoviecalendar.subscribe_movie')
    def test_disabling_revokes_a_prepared_handoff(self, subscribe):
        plugin = self.plugin(auto_subscribe=True)

        def disable_before_write(movie, authorize):
            plugin.stop_service()
            authorize()

        subscribe.side_effect = disable_before_write
        plugin.auto_subscribe_today()
        self.assertEqual(self.state, {})
        self.assertEqual(plugin.get_service(), [])

    @patch('simplemoviecalendar.subscribe_movie', return_value=(42, ''))
    def test_overlapping_scan_is_skipped(self, subscribe):
        plugin = self.plugin(auto_subscribe=True)
        plugin._auto_lock.acquire()
        try:
            plugin.auto_subscribe_today()
        finally:
            plugin._auto_lock.release()
        subscribe.assert_not_called()
        plugin.auto_subscribe_today()
        subscribe.assert_called_once()

    @patch('simplemoviecalendar.subscribe_movie', return_value=(42, ''))
    def test_midnight_revokes_old_day_handoff(self, subscribe):
        plugin = self.plugin(auto_subscribe=True)
        with patch('simplemoviecalendar.beijing_today', side_effect=[DAY, '2026-12-13']):
            plugin.auto_subscribe_today()
        subscribe.assert_not_called()

    @patch('simplemoviecalendar.subscribe_movie', side_effect=[OSError('failure'), (43, '')])
    def test_one_movie_failure_does_not_stop_the_rest(self, subscribe):
        self.snapshot['movies'].append({**MOVIE, 'id': 'second'})
        self.snapshot['releases'].append(release('second'))
        self.plugin(auto_subscribe=True).auto_subscribe_today()
        self.assertEqual(subscribe.call_count, 2)
        self.assertEqual(self.state['auto_subscribe_v1']['handled'], ['second'])

    def test_form_defaults_and_old_view_settings_remain_valid(self):
        plugin = self.plugin(refresh_minutes='45', dashboard_count='12')
        self.assertEqual(plugin._refresh_minutes, 45)
        self.assertEqual(plugin._dashboard_count, 12)
        form, defaults = plugin.get_form()
        self.assertFalse(defaults['auto_subscribe'])
        self.assertEqual(defaults['auto_subscribe_minutes'], 60)
        def walk(nodes):
            for node in nodes:
                yield node
                yield from walk(node.get('content') or [])

        controls = list(walk(form))
        models = [node.get('props', {}).get('model') for node in controls]
        self.assertIn('auto_subscribe', models)
        self.assertIn('auto_subscribe_minutes', models)
        self.assertTrue(any(
            node['component'] == 'VRow'
            and {'cols': 12, 'md': 6} in [child.get('props') for child in node.get('content', [])]
            for node in controls
        ))
        self.assertTrue(all(
            node.get('props', {}).get('class') for node in controls
            if node['component'] == 'VTextField'
        ))


if __name__ == '__main__':
    unittest.main()
