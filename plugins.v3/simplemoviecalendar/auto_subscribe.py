"""Select due digital or streaming releases and hand them to the host subscription chain."""
from __future__ import annotations

import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.schemas.types import MediaSource, MediaType

from .calendar import BEIJING, _text, _valid_day


def _online_release_due(release: dict, now: datetime) -> bool:
    if release.get('kind') not in {'digital', 'streaming'} or not _valid_day(release):
        return False
    clock = release.get('time')
    if clock in (None, ''):
        return release['date'] == now.date().isoformat()
    if not isinstance(clock, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', clock):
        return False
    try:
        zone = ZoneInfo(release['timezone']) if release.get('timezone') else BEIJING
        scheduled = datetime.combine(date.fromisoformat(release['date']), time.fromisoformat(clock), zone)
        local = scheduled.astimezone(BEIJING)
    except (ZoneInfoNotFoundError, TypeError, ValueError, OverflowError):
        return False
    return local.date() == now.date() and local <= now


def online_movies_due(snapshot: dict, now: datetime) -> list[dict]:
    """Match visible movies whose digital or streaming release is due today in Beijing."""
    now = now.astimezone(BEIJING)
    due = {r['movie_id'] for r in snapshot['releases'] if _online_release_due(r, now)}
    return [movie for movie in snapshot['movies'] if not movie.get('hidden') and movie['id'] in due]


def subscribe_movie(movie: dict, authorize) -> tuple[int | None, str]:
    """Use explicit identities and leave all search/download options to MoviePilot."""
    from app.chain.media import MediaChain
    from app.chain.subscribe import SubscribeChain

    title = next((_text(movie.get(key)) for key in ('title_zh', 'title_original', 'title_source')
                  if _text(movie.get(key))), '')
    if not title:
        return None, '缺少片名'

    imdb = _text(movie.get('imdb_id')).lower()
    douban = _text(movie.get('douban_id'))
    identity = None
    if re.fullmatch(r'tt[0-9]{7,}', imdb):
        matched = MediaChain().match_tmdbinfo(mtype=MediaType.MOVIE, imdbid=imdb)
        tmdb_id = str((matched or {}).get('id', ''))
        if re.fullmatch(r'[1-9][0-9]*', tmdb_id):
            identity = (MediaSource.TMDB, tmdb_id)
    if identity is None and re.fullmatch(r'[1-9][0-9]*', douban):
        identity = (MediaSource.Douban, douban)
    if identity is None:
        return None, '未找到可用的 TMDB 或豆瓣身份'

    authorize()
    year = movie.get('year')
    return SubscribeChain().add(
        title=title, year=str(year) if type(year) is int else '', mtype=MediaType.MOVIE,
        media_source=identity[0], media_id=identity[1], message=False, exist_ok=True,
        _authorize=authorize,
    )
