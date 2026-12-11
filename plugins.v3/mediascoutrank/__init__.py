import datetime
import json
import random
import re
from threading import Event
from typing import Tuple, List, Dict, Any
from urllib.parse import parse_qs, urlparse

import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.chain.download import DownloadChain
from app.chain.subscribe import SubscribeChain
from app.chain.tmdb import TmdbChain
from app.sdk.config import settings
from app.sdk.media import MediaInfo
from app.sdk.browser import launch_browser_context
from app.sdk.media import MetaInfo
from app.sdk.logging import logger
from app.plugins import _PluginBase
from app.schemas import MediaSource, MediaType
from app.sdk.network import RequestUtils
from app.sdk.media import normalize_media_source, resolve_media_identity

from .history import already_sent, title_key


class MediaScoutRank(_PluginBase):
    """
    获取猫眼的排行榜进行订阅,建议每天一次
    电影获取的url: https://piaofang.maoyan.com/dashboard-ajax/movie
    电视剧获取的url: {tv_url}?showDate=20240223&seriesType=0&platformType=0
        参数 showDate: 时间具体到天
        参数 seriesType: 代表类型 0: 电视剧 1: 网络剧 2: 综艺 不传递-1代表电视剧+网络剧
        参数 platformType: 代表平台 0 全网 3 腾讯视频 2 爱奇艺 1 优酷 7 芒果 5 搜狐 4 乐视 6 PPTV 20 网络电影networkHot=3

    详情链接:
    https://piaofang.maoyan.com/dashboard/movie?movieId=1489349
    https://piaofang.maoyan.com/dashboard/web-heat?movieId=1484643

    """
    # 插件名称
    plugin_name = "MediaScout榜单订阅"
    # 插件描述
    plugin_desc = "监控猫眼榜单，并通过媒体增强的 Telegram 个人账号发送订阅命令。"
    # 插件图标
    plugin_icon = "https://raw.githubusercontent.com/baozaodetudou/MoviePilot-Plugins/main/icons/maoyan.jpg"
    # 插件版本
    plugin_version = "1.0.4"
    # 插件作者
    plugin_author = "逗猫"
    # 作者主页
    author_url = "https://github.com/baozaodetudou"
    # 插件配置项ID前缀
    plugin_config_prefix = "mediascoutrank_"
    # 加载顺序
    plugin_order = 6
    # 可使用的用户级别
    auth_level = 1

    # 退出事件
    _event = Event()
    # 私有属性
    downloadchain: DownloadChain = None
    subscribechain: SubscribeChain = None
    _scheduler = None
    _enabled = False
    _onlyonce = False
    _cron = ""
    _clear = False
    # type细分 movie: 电影 web-heat 电视榜单 web-tv 网剧 zongyi 综艺  web-movie 网络电影
    _type = ['movie', 'web-heat', 'web-tv', 'zongyi', 'web-movie']

    _num = 10
    _all_enabled: bool = False
    _all_num = 10
    _tx_enabled: bool = False
    _tx_num = 10
    _iqy_enabled: bool = False
    _iqy_num = 10
    _mg_enabled: bool = False
    _mg_num = 10
    _yk_enabled: bool = False
    _yk_num = 10
    _telegram_bot = ""

    def init_plugin(self, config: dict = None):
        self.downloadchain = DownloadChain()
        self.subscribechain = SubscribeChain()

        if config:
            self._enabled = config.get("enabled")
            self._cron = config.get("cron")
            self._clear = config.get("clear")
            self._onlyonce = config.get("onlyonce")

            self._type = config.get("type")
            self._num = config.get("num", 10)

            self._all_enabled = config.get("all_enabled", False)
            self._tx_enabled = config.get("tx_enabled", False)
            self._iqy_enabled = config.get("iqy_enabled", False)
            self._mg_enabled = config.get("mg_enabled", False)
            self._yk_enabled = config.get("yk_enabled", False)
            self._all_num = config.get("all_num", 10)
            self._tx_num = config.get("tx_num", 10)
            self._iqy_num = config.get("iqy_num", 10)
            self._mg_num = config.get("mg_num", 10)
            self._yk_num = config.get("yk_num", 10)
            self._telegram_bot = str(config.get("telegram_bot") or "").strip()

        self.__migrate_history_identity()

        # 停止现有任务
        self.stop_service()

        # 启动服务
        # 清理插件历史
        if self._clear:
            self.del_data(key="history")
            self._clear = False
            self.__update_config()
            logger.info("历史清理完成")

        if self._enabled or self._onlyonce:
            self._scheduler = BackgroundScheduler(timezone=settings.TZ)
            # 周期执行
            if self._cron:
                logger.info(f"MediaScout榜单订阅服务启动，周期：{self._cron}")
                try:
                    self._scheduler.add_job(func=self.__refresh_maoyan,
                                            trigger=CronTrigger.from_crontab(self._cron),
                                            name="MediaScout榜单订阅")
                except Exception as e:
                    logger.error(f"MediaScout榜单订阅服务启动失败，错误信息：{str(e)}")
                    self.systemmessage.put(f"MediaScout榜单订阅服务启动失败，错误信息：{str(e)}")
            else:
                self._scheduler.add_job(func=self.__refresh_maoyan, trigger=CronTrigger.from_crontab("0 9 * * *"),
                                        name="MediaScout榜单订阅")
                logger.info("MediaScout榜单订阅服务启动，周期：每天 09:00")

            # 一次性执行
            if self._onlyonce:
                logger.info("MediaScout榜单订阅服务启动，立即运行一次")
                self._scheduler.add_job(func=self.__refresh_maoyan, trigger='date',
                                        run_date=datetime.datetime.now(
                                            tz=pytz.timezone(settings.TZ)) + datetime.timedelta(seconds=3)
                                        )
                # 关闭一次性开关
                self._onlyonce = False
                # 保存配置
                self.__update_config()

            if self._scheduler.get_jobs():
                # 启动服务
                self._scheduler.print_jobs()
                self._scheduler.start()

    def get_state(self) -> bool:
        return self._enabled

    def __migrate_history_identity(self) -> None:
        """将旧榜单历史的 TMDB ID 原地迁移为统一媒体身份。"""
        history = self.get_data("history")
        if not isinstance(history, list):
            return
        changed = False
        for item in history:
            if not isinstance(item, dict):
                continue
            media_source, media_id = resolve_media_identity(
                media_source=item.get("media_source"),
                media_id=item.get("media_id"),
            )
            if not media_source:
                media_source, media_id = resolve_media_identity(
                    media_source=MediaSource.TMDB,
                    media_id=item.get("tmdbid"),
                )
            if not media_source:
                continue
            migrated = {key: value for key, value in item.items() if key != "tmdbid"}
            migrated["media_source"] = media_source.value
            migrated["media_id"] = media_id
            if migrated != item:
                item.clear()
                item.update(migrated)
                changed = True
        if changed:
            self.save_data("history", history)

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        pass

    def get_api(self) -> List[Dict[str, Any]]:
        pass

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        return [
            {
                'component': 'VForm',
                'content': [
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {'cols': 12, 'md': 6},
                                'content': [{
                                    'component': 'VTextField',
                                    'props': {
                                        'model': 'telegram_bot',
                                        'label': '目标 Telegram Bot 用户名',
                                        'placeholder': '@example_bot',
                                    }
                                }]
                            },
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'enabled',
                                            'label': '启用插件',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'onlyonce',
                                            'label': '立即运行一次',
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VCronField',
                                        'props': {
                                            'model': 'cron',
                                            'label': '执行周期',
                                            'placeholder': '5位cron表达式，留空自动'
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'clear',
                                            'label': '清理历史记录',
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 22,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'chips': True,
                                            'multiple': True,
                                            'model': 'type',
                                            'label': '订阅类型',
                                            'items': [
                                                {'title': '电影票房榜单', 'value': 'movie'},
                                                {'title': '电视剧热度榜单', 'value': 'web-heat'},
                                                {'title': '网剧热度榜单', 'value': 'web-tv'},
                                                {'title': '综艺热度榜单', 'value': 'zongyi'},
                                                {'title': '网络电影榜单', 'value': 'web-movie'},
                                            ]
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 22,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'multiple': False,
                                            'chips': True,
                                            'model': 'num',
                                            'label': '电影榜单条数',
                                            'items': [
                                                {'title': '1', 'value': 1},
                                                {'title': '2', 'value': 2},
                                                {'title': '3', 'value': 3},
                                                {'title': '5', 'value': 5},
                                                {'title': '7', 'value': 7},
                                                {'title': '10', 'value': 10}
                                            ]
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VAlert',
                                        'props': {
                                            'type': 'info',
                                            'variant': 'tonal',
                                            'text': '下边针对电视剧，网剧，综艺的细分类进行设置不开启则不订阅电视剧；'
                                                    '控制是并行的都打开会都进行订阅当然重复会进行过滤。'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'all_enabled',
                                            'label': '全网热门订阅',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'multiple': False,
                                            'chips': True,
                                            'model': 'all_num',
                                            'label': '榜单条数',
                                            'items': [
                                                {'title': '1', 'value': 1},
                                                {'title': '2', 'value': 2},
                                                {'title': '3', 'value': 3},
                                                {'title': '5', 'value': 5},
                                                {'title': '7', 'value': 7},
                                                {'title': '10', 'value': 10}
                                            ]
                                        }
                                    }
                                ]
                            }

                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'tx_enabled',
                                            'label': '腾讯热门订阅',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'multiple': False,
                                            'chips': True,
                                            'model': 'tx_num',
                                            'label': '腾讯榜单条数',
                                            'items': [
                                                {'title': '1', 'value': 1},
                                                {'title': '2', 'value': 2},
                                                {'title': '3', 'value': 3},
                                                {'title': '5', 'value': 5},
                                                {'title': '7', 'value': 7},
                                                {'title': '10', 'value': 10}
                                            ]
                                        }
                                    }
                                ]
                            }

                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'iqy_enabled',
                                            'label': '爱奇艺热门订阅',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'multiple': False,
                                            'chips': True,
                                            'model': 'iqy_num',
                                            'label': '爱奇艺榜单条数',
                                            'items': [
                                                {'title': '1', 'value': 1},
                                                {'title': '2', 'value': 2},
                                                {'title': '3', 'value': 3},
                                                {'title': '5', 'value': 5},
                                                {'title': '7', 'value': 7},
                                                {'title': '10', 'value': 10}
                                            ]
                                        }
                                    }
                                ]
                            }

                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'mg_enabled',
                                            'label': '芒果热门订阅',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'multiple': False,
                                            'chips': True,
                                            'model': 'mg_num',
                                            'label': '芒果榜单条数',
                                            'items': [
                                                {'title': '1', 'value': 1},
                                                {'title': '2', 'value': 2},
                                                {'title': '3', 'value': 3},
                                                {'title': '5', 'value': 5},
                                                {'title': '7', 'value': 7},
                                                {'title': '10', 'value': 10}
                                            ]
                                        }
                                    }
                                ]
                            }

                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'yk_enabled',
                                            'label': '优酷热门订阅',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 6
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'multiple': False,
                                            'chips': True,
                                            'model': 'yk_num',
                                            'label': '优酷榜单条数',
                                            'items': [
                                                {'title': '1', 'value': 1},
                                                {'title': '2', 'value': 2},
                                                {'title': '3', 'value': 3},
                                                {'title': '5', 'value': 5},
                                                {'title': '7', 'value': 7},
                                                {'title': '10', 'value': 10}
                                            ]
                                        }
                                    }
                                ]
                            }

                        ]
                    },
                ]
            }
        ], {
            "enabled": False,
            "onlyonce": False,
            "cron": "",
            "clear": False,
            "type": ['movie', 'web-heat', 'web-tv', 'zongyi', 'web-movie'],
            "num": 10,
            "all_enabled": False,
            "tx_enabled": False,
            "iqy_enabled": False,
            "mg_enabled": False,
            "yk_enabled": False,
            "all_num": 10,
            "tx_num": 10,
            "iqy_num": 10,
            "yk_num": 10,
            "telegram_bot": "",
        }

    def __lookup_poster(self, title: str, year: int | None, mtype: MediaType) -> tuple[str, bool]:
        """识别榜单标题并返回海报；布尔值表示本次识别是否完成。"""
        try:
            meta = MetaInfo(title)
            meta.year = year
            mediainfo: MediaInfo = self.chain.recognize_media(
                meta=meta,
                mtype=mtype,
                cache=True,
            )
            if not mediainfo:
                return "", True
            return str(mediainfo.get_poster_image() or ""), True
        except Exception as error:
            logger.warning(f"获取榜单海报失败：{title}，{type(error).__name__}")
            return "", False

    def get_page(self) -> List[dict]:
        """
        拼装插件详情页面，需要返回页面配置，同时附带数据
        """
        # 查询历史记录
        historys = self.get_data('history') or []
        if not historys:
            return [
                {
                    'component': 'div',
                    'text': '暂无订阅历史',
                    'props': {
                        'class': 'text-center pa-6 text-medium-emphasis',
                    }
                }
            ]
        if not isinstance(historys, list):
            historys = [historys]

        # 旧历史没有保存海报时补录一次，不重新发送订阅命令。
        history_changed = False
        for history in historys:
            if (
                not isinstance(history, dict)
                or history.get("poster")
                or history.get("poster_lookup_attempted")
            ):
                continue
            if history.get("type") == MediaType.MOVIE.value:
                mtype = MediaType.MOVIE
            elif history.get("type") == MediaType.TV.value:
                mtype = MediaType.TV
            else:
                continue
            title = str(history.get("title") or "").strip()
            if not title:
                continue
            poster, completed = self.__lookup_poster(
                title=title,
                year=history.get("year"),
                mtype=mtype,
            )
            if poster:
                history["poster"] = poster
            if completed:
                history["poster_lookup_attempted"] = True
            history_changed = history_changed or bool(poster) or completed
        if history_changed:
            self.save_data("history", historys)

        def safe_text(value, default: str = "—") -> str:
            """
            统一处理历史记录里的空值，避免详情页直接显示 None。
            """
            if value is None:
                return default
            text = str(value).strip()
            if not text or text.lower() == "none":
                return default
            return text

        def tmdb_href(media_type: str, tmdb_id) -> str:
            """
            根据媒体类型生成 TMDB 链接，缺少 ID 时显示占位。
            """
            clean_id = safe_text(tmdb_id, "")
            if not clean_id:
                return ""
            if media_type == MediaType.TV.value:
                return f"https://www.themoviedb.org/tv/{clean_id}"
            return f"https://www.themoviedb.org/movie/{clean_id}"

        # 数据按时间降序排序，并兼容旧历史中 time 为空的情况。
        historys = sorted(historys, key=lambda x: x.get('time') or "", reverse=True)
        items = []
        for index, history in enumerate(historys, start=1):
            media_type = safe_text(history.get("type"), "未知")
            platform = safe_text(history.get("platformDesc"), "未知")
            items.append({
                "index": index,
                "title": safe_text(history.get("title"), "未命名"),
                "release_info": safe_text(history.get("releaseInfo"), "暂无上线信息"),
                "platform": platform,
                "type": media_type,
                "time": safe_text(history.get("time"), "未知时间"),
                "poster": safe_text(history.get("poster"), ""),
                "tmdb_href": tmdb_href(
                    media_type,
                    history.get("media_id")
                    if normalize_media_source(history.get("media_source")) == MediaSource.TMDB
                    else None,
                ),
            })

        movie_count = sum(1 for item in items if item.get("type") == MediaType.MOVIE.value)
        tv_count = sum(1 for item in items if item.get("type") == MediaType.TV.value)
        platform_count = len({item.get("platform") for item in items if item.get("platform") != "未知"})

        def stat_card(title: str, value: str, color: str) -> dict:
            """
            顶部统计卡片，帮助快速掌握历史记录规模。
            """
            return {
                'component': 'VCol',
                'props': {
                    'cols': 12,
                    'md': 3
                },
                'content': [
                    {
                        'component': 'VCard',
                        'props': {
                            'variant': 'tonal',
                            'color': color,
                            'class': 'pa-2'
                        },
                        'content': [
                            {
                                'component': 'VCardSubtitle',
                                'props': {
                                    'class': 'pb-0'
                                },
                                'text': title
                            },
                            {
                                'component': 'VCardTitle',
                                'props': {
                                    'class': 'text-h6 pt-1'
                                },
                                'text': value
                            }
                        ]
                    }
                ]
            }

        def history_card(item: dict) -> dict:
            """
            订阅历史卡片，保留海报和关键信息，同时压缩卡片高度。
            """
            title_node = {
                'component': 'a' if item.get("tmdb_href") else 'span',
                'props': {
                    'href': item.get("tmdb_href"),
                    'target': '_blank',
                    'class': 'text-decoration-none'
                } if item.get("tmdb_href") else {},
                'text': item.get("title")
            }
            poster_node = {
                'component': 'VImg',
                'props': {
                    'src': item.get("poster"),
                    'height': 132,
                    'width': 88,
                    'aspect-ratio': '2/3',
                    'class': 'rounded flex-shrink-0',
                    'cover': True
                }
            } if item.get("poster") else {
                'component': 'div',
                'props': {
                    'class': 'd-flex align-center justify-center rounded bg-grey-lighten-3 text-caption text-medium-emphasis flex-shrink-0',
                    'style': {
                        'width': '88px',
                        'height': '132px'
                    }
                },
                'text': '无海报'
            }

            return {
                'component': 'VCard',
                'props': {
                    'variant': 'outlined',
                    'class': 'h-100'
                },
                'content': [
                    {
                        'component': 'div',
                        'props': {
                            'class': 'd-flex flex-nowrap ga-3 pa-3'
                        },
                        'content': [
                            poster_node,
                            {
                                'component': 'div',
                                'props': {
                                    'class': 'min-w-0 flex-grow-1'
                                },
                                'content': [
                                    {
                                        'component': 'div',
                                        'props': {
                                            'class': 'text-subtitle-2 font-weight-bold text-truncate mb-2'
                                        },
                                        'content': [title_node]
                                    },
                                    {
                                        'component': 'div',
                                        'props': {
                                            'class': 'd-flex flex-wrap ga-1 mb-2'
                                        },
                                        'content': [
                                            {
                                                'component': 'VChip',
                                                'props': {
                                                    'size': 'x-small',
                                                    'variant': 'tonal',
                                                    'color': 'indigo'
                                                },
                                                'text': item.get("type")
                                            },
                                            {
                                                'component': 'VChip',
                                                'props': {
                                                    'size': 'x-small',
                                                    'variant': 'tonal',
                                                    'color': 'teal'
                                                },
                                                'text': item.get("platform")
                                            }
                                        ]
                                    },
                                    {
                                        'component': 'div',
                                        'props': {
                                            'class': 'text-body-2 mb-1'
                                        },
                                        'text': item.get("release_info")
                                    },
                                    {
                                        'component': 'div',
                                        'props': {
                                            'class': 'text-caption text-medium-emphasis'
                                        },
                                        'text': f"订阅时间：{item.get('time')}"
                                    }
                                ]
                            }
                        ]
                    }
                ]
            }

        page_size = 8
        pages = [items[index:index + page_size] for index in range(0, len(items), page_size)]
        page_items = []
        for page_index, page_records in enumerate(pages, start=1):
            page_items.append({
                'component': 'VWindowItem',
                'content': [
                    {
                        'component': 'div',
                        'props': {
                            'class': 'd-flex justify-space-between align-center mb-2 text-caption text-medium-emphasis'
                        },
                        'content': [
                            {
                                'component': 'span',
                                'text': f"第 {page_index} / {len(pages)} 页"
                            },
                            {
                                'component': 'span',
                                'text': f"本页 {len(page_records)} 条"
                            }
                        ]
                    },
                    {
                        'component': 'div',
                        'props': {
                            'class': 'grid gap-3 grid-info-card'
                        },
                        'content': [history_card(item) for item in page_records]
                    }
                ]
            })

        return [
            {
                'component': 'VRow',
                'props': {
                    'class': 'mb-2'
                },
                'content': [
                    stat_card("订阅记录", f"{len(items)} 条", "primary"),
                    stat_card("电影", f"{movie_count} 条", "deep-orange"),
                    stat_card("剧集/综艺", f"{tv_count} 条", "indigo"),
                    stat_card("来源平台", f"{platform_count} 个", "teal"),
                ]
            },
            {
                'component': 'VWindow',
                'props': {
                    'show-arrows': 'hover'
                },
                'content': page_items
            }
        ]

    def stop_service(self):
        """
        停止服务
        """
        try:
            if self._scheduler:
                self._scheduler.remove_all_jobs()
                if self._scheduler.running:
                    self._event.set()
                    self._scheduler.shutdown()
                    self._event.clear()
                self._scheduler = None
        except Exception as e:
            print(str(e))

    def __update_config(self):
        """
        列新配置
        """

        self.update_config({
            "enabled": self._enabled,
            "cron": self._cron,
            "clear": self._clear,
            "onlyonce": self._onlyonce,
            "type": self._type,
            "num": self._num,
            "all_enabled": self._all_enabled,
            "tx_enabled": self._tx_enabled,
            "iqy_enabled": self._iqy_enabled,
            "mg_enabled": self._mg_enabled,
            "yk_enabled": self._yk_enabled,
            "all_num": self._all_num,
            "tx_num": self._tx_num,
            "iqy_num": self._iqy_num,
            "mg_num": self._mg_num,
            "yk_num": self._yk_num,
            "telegram_bot": self._telegram_bot,
        })

    def __refresh_maoyan(self):
        """
        刷新榜单数据
        电影获取的url:
        https://piaofang.maoyan.com/dashboard-ajax/movie
        电视剧获取的url:
        {tv_url}?showDate=20240223&seriesType=0&platformType=0
        参数 showDate: 时间具体到天
        参数 seriesType: 代表类型 0: 电视剧 1: 网络剧 2: 综艺 不传递-1代表电视剧+网络剧
        参数 platformType: 代表平台 0 全网 3 腾讯视频 2 爱奇艺 1 优酷 7 芒果 5 搜狐 4 乐视 6 PPTV
        """
        logger.info(f"开始刷新榜单...")
        # 获取当前日期时间
        current_time = datetime.datetime.now()
        nums = self._num
        #
        history: List[dict] = self.get_data('history') or []
        #
        movie_url = ''
        web_movie_url = ''
        tv_urls = []
        # 获取当前日期时间格式化为字符串
        maoyan_url = 'https://piaofang.maoyan.com'
        if 'movie' in self._type:
            movie_url = f'{maoyan_url}/dashboard-ajax/movie'
        if 'web-movie' in self._type:
            web_movie_url = f'{maoyan_url}/dashboard/web-heat'
        # 0: 电视剧  1: 网络剧 2: 综艺 不传递-1代表电视剧+网络剧
        # 参数 platformType: 代表平台 0 全网 3 腾讯视频 2 爱奇艺 1 优酷 7 芒果
        # 电视剧
        tv_url = f'{maoyan_url}/dashboard/webHeatData'
        if 'web-heat' in self._type:
            # 全网
            if self._all_enabled:
                url = f'{tv_url}?seriesType=0&platformType=&showDate=2'
                tv_urls.append([url, self._all_num])
            # tx
            if self._tx_enabled:
                url = f'{tv_url}?seriesType=0&platformType=3&showDate=2'
                tv_urls.append([url, self._tx_num])
            # iqy
            if self._iqy_enabled:
                url = f'{tv_url}?seriesType=0&platformType=2&showDate=2'
                tv_urls.append([url, self._iqy_num])
            # mg
            if self._mg_enabled:
                url = f'{tv_url}?seriesType=0&platformType=7&showDate=2'
                tv_urls.append([url, self._mg_num])
            # yk
            if self._yk_enabled:
                url = f'{tv_url}?seriesType=0&platformType=1&showDate=2'
                tv_urls.append([url, self._yk_num])
        # 网剧
        if 'web-tv' in self._type:
            # 全网
            if self._all_enabled:
                url = f'{tv_url}?seriesType=1&platformType=&showDate=2'
                tv_urls.append([url, self._all_num])
            # tx
            if self._tx_enabled:
                url = f'{tv_url}?seriesType=1&platformType=3&showDate=2'
                tv_urls.append([url, self._tx_num])
            # iqy
            if self._iqy_enabled:
                url = f'{tv_url}?seriesType=1&platformType=2&showDate=2'
                tv_urls.append([url, self._iqy_num])
            # mg
            if self._mg_enabled:
                url = f'{tv_url}?seriesType=1&platformType=7&showDate=2'
                tv_urls.append([url, self._mg_num])
            # yk
            if self._yk_enabled:
                url = f'{tv_url}?seriesType=1&platformType=1&showDate=2'
                tv_urls.append([url, self._yk_num])
        # 综艺
        if 'zongyi' in self._type:
            # 全网
            if self._all_enabled:
                url = f'{tv_url}?seriesType=2&platformType=&showDate=2'
                tv_urls.append([url, self._all_num])
            # tx
            if self._tx_enabled:
                url = f'{tv_url}?seriesType=2&platformType=3&showDate=2'
                tv_urls.append([url, self._tx_num])
            # iqy
            if self._iqy_enabled:
                url = f'{tv_url}?seriesType=2&platformType=2&showDate=2'
                tv_urls.append([url, self._iqy_num])
            # mg
            if self._mg_enabled:
                url = f'{tv_url}?seriesType=2&platformType=7&showDate=2'
                tv_urls.append([url, self._mg_num])
            # yk
            if self._yk_enabled:
                url = f'{tv_url}?seriesType=2&platformType=1&showDate=2'
                tv_urls.append([url, self._yk_num])
        tv_list = []
        movie_list = []
        try:
            movie_list, tv_list = self.__get_url_info(movie_url, tv_urls, web_movie_url, nums)
        except Exception as e:
            logger.warn(e)
        self.set_sub(movie_list, history, MediaType.MOVIE)
        self.set_sub(tv_list, history, MediaType.TV)
        # 保存历史记录
        self.save_data('history', history)
        logger.info(f"MediaScout订阅刷新完成")

    def set_sub(self, addr_list, history, mtype):
        """
        将榜单新条目以 Telegram 订阅命令发送给指定 Bot。
        """
        current_time = datetime.datetime.now()
        for addr in addr_list:
            try:
                title = str(addr.get('title') or "").strip()
                if not title:
                    continue
                try:
                    subtract = int(''.join(re.findall(r'\d', addr.get('releaseInfo'))))
                    target_time = current_time - datetime.timedelta(days=subtract)
                    year = target_time.year
                except Exception as e:
                    logger.warn(e)
                    year = None
                normalized_title = title_key(title)
                if already_sent(history, title):
                    continue
                if not self._telegram_bot:
                    logger.error("MediaScout榜单订阅未配置目标 Telegram Bot 用户名")
                    continue
                from app.runtime.extensions.plugin.manager import PluginManager
                enhancer = next(
                    (plugin for plugin in PluginManager().running_plugins.values()
                     if type(plugin).__name__ == "EmeTools"),
                    None,
                )
                if not enhancer:
                    logger.error("MediaScout榜单订阅无法发送：媒体增强插件未运行")
                    continue
                result = enhancer.send_telegram_user_message(self._telegram_bot, f"订阅 {title}")
                if not result or not result.get("ok"):
                    logger.error(f"Telegram 发送未确认：{title}")
                    continue
                unique_flag = f"mediascoutrank: {normalized_title}"
                poster, _ = self.__lookup_poster(title, year, mtype)
                history.append({
                    "title": title,
                    "releaseInfo": addr.get('releaseInfo'),
                    "platformDesc": addr.get('platformDesc', '未知'),
                    "type": mtype.value,
                    "year": year,
                    "poster": poster,
                    "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "unique": unique_flag
                })
                logger.info(f"Telegram 已发送订阅命令：{title}")
            except Exception as e:
                logger.error(f"Telegram 发送榜单条目失败：{type(e).__name__}")

    @staticmethod
    def __safe_int(value) -> int | None:
        """
        将季号字段安全转换为整数，转换失败时返回空值。
        """
        try:
            if value is None or value == "":
                return None
            return int(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def __get_season_number(cls, season_info) -> int | None:
        """
        从 TMDB 季信息对象或字典中提取有效季号。
        """
        if isinstance(season_info, dict):
            return cls.__safe_int(season_info.get("season_number"))
        return cls.__safe_int(getattr(season_info, "season_number", None))

    @classmethod
    def __latest_season_from_info(cls, season_infos) -> int | None:
        """
        从 TMDB 季列表中过滤第 0 季后取最新季号。
        """
        seasons = []
        for season_info in season_infos or []:
            season = cls.__get_season_number(season_info)
            if season is not None and season > 0:
                seasons.append(season)
        return max(seasons) if seasons else None

    @classmethod
    def __latest_season_from_media_seasons(cls, seasons) -> int | None:
        """
        从 MediaInfo.seasons 的季号键中过滤第 0 季后取最新季号。
        """
        season_numbers = []
        for season in (seasons or {}).keys():
            season_number = cls.__safe_int(season)
            if season_number is not None and season_number > 0:
                season_numbers.append(season_number)
        return max(season_numbers) if season_numbers else None

    def __latest_tmdb_season(self, mediainfo: MediaInfo) -> int | None:
        """
        查询 TMDB 或识别结果中的季信息，返回最新的有效季号。
        """
        tmdb_media_id = (
            mediainfo.media_id
            if normalize_media_source(mediainfo.media_source) == MediaSource.TMDB
            else None
        )
        if tmdb_media_id:
            try:
                latest_season = self.__latest_season_from_info(
                    TmdbChain().tmdb_seasons(tmdbid=tmdb_media_id)
                )
                if latest_season:
                    return latest_season
            except Exception as err:
                logger.warn(f"查询 TMDB 季信息失败，标题：{getattr(mediainfo, 'title', '')}，错误：{err}")

        latest_season = self.__latest_season_from_info(getattr(mediainfo, "season_info", None))
        if latest_season:
            return latest_season

        latest_season = self.__latest_season_from_media_seasons(getattr(mediainfo, "seasons", None))
        if latest_season:
            return latest_season

        return self.__safe_int(getattr(mediainfo, "number_of_seasons", None))

    def __resolve_tv_subscribe_season(self, title: str, meta: MetaInfo, mediainfo: MediaInfo) -> int | None:
        """
        决定猫眼剧集订阅季号：标题显式季号优先，否则使用 TMDB 最新季。
        """
        if meta.begin_season:
            return meta.begin_season

        latest_season = self.__latest_tmdb_season(mediainfo=mediainfo)
        if latest_season:
            meta.begin_season = latest_season
            logger.info(f"猫眼标题 {title} 未指定季号，按 TMDB 最新季 S{latest_season:02d} 订阅")
            return latest_season

        return None

    @staticmethod
    def __get_http_json(url: str, headers: dict, source_name: str) -> dict:
        """请求普通 JSON 接口，并保留可诊断的失败信息。"""
        response = RequestUtils().get_res(url, headers=headers)
        if response is None:
            raise RuntimeError(f"{source_name} 请求失败（接口未返回成功响应）")

        status_code = getattr(response, "status_code", None)
        content_type = (getattr(response, "headers", {}) or {}).get("content-type", "")
        text = getattr(response, "text", "") or ""
        if status_code and status_code != 200:
            raise RuntimeError(f"{source_name} HTTP {status_code}")
        if not text.strip():
            raise RuntimeError(f"{source_name} 返回空内容")
        if "json" not in content_type.lower():
            raise RuntimeError(f"{source_name} 返回非 JSON 内容（{content_type or '未知类型'}）")
        try:
            return response.json()
        except (TypeError, ValueError) as err:
            raise RuntimeError(f"{source_name} JSON 解析失败: {err}") from err

    @staticmethod
    def __get_browser_json(
        page, path: str, source_name: str, allow_empty_status: bool = False
    ) -> dict:
        """在猫眼网页的 H5Guard 环境中请求加密接口。"""
        separator = "&" if "?" in path else "?"
        request_path = (
            f"/i/api{path}{separator}yodaReady=h5&csecplatform=4&csecversion=4.3.0"
        )
        result = None
        for attempt in range(3):
            try:
                result = page.evaluate(
                    """
                    async ({url}) => {
                      const meta = name =>
                        document.querySelector(`meta[name="${name}"]`)?.getAttribute('content') || '';
                      const headers = {Accept: 'application/json, text/plain, */*'};
                      const uid = meta('csrf');
                      const deviceId = meta('deviceId');
                      const channelId = meta('channelId');
                      if (uid) headers.uid = uid;
                      if (deviceId) headers.uuid = deviceId;
                      if (channelId) headers.channelId = channelId;
                      let lastError = '';
                      for (let attempt = 0; attempt < 4; attempt += 1) {
                        try {
                          const response = await fetch(url, {headers});
                          const text = await response.text();
                          if (response.ok && text.trim()) {
                            return {
                              status: response.status,
                              contentType: response.headers.get('content-type') || '',
                              text
                            };
                          }
                          lastError = `HTTP ${response.status}`;
                        } catch (error) {
                          lastError = String(error);
                        }
                        await new Promise(resolve => setTimeout(resolve, 1000));
                      }
                      return {status: 0, contentType: '', text: '', error: lastError};
                    }
                    """,
                    {"url": request_path},
                )
                break
            except Exception as err:
                if "execution context was destroyed" not in str(err).lower() or attempt == 2:
                    raise
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=15000)
                except Exception:
                    pass
        if not result or result.get("status") != 200:
            detail = (result or {}).get("error") or f"HTTP {(result or {}).get('status', 0)}"
            raise RuntimeError(f"{source_name} 请求失败（{detail}）")
        if "json" not in (result.get("contentType") or "").lower():
            raise RuntimeError(f"{source_name} 返回非 JSON 内容")
        try:
            payload = json.loads(result.get("text") or "")
        except (TypeError, ValueError) as err:
            raise RuntimeError(f"{source_name} JSON 解析失败: {err}") from err
        if not payload.get("status") and not allow_empty_status:
            raise RuntimeError(f"{source_name} 返回失败状态")
        return payload

    def __get_url_info(self, movie_url, tv_urls, web_movie_url, num=10):
        """
        根据url获取
        """
        movies_list = []
        tv_list = []
        user_agent = self.get_random_user_agent()
        headers = {
            'User-Agent': user_agent,
        }
        if movie_url:
            try:
                res = self.__get_http_json(movie_url, headers, "电影票房榜")
                data = res.get('movieList', {}).get('list', [])
                def info(movie):
                    infos = movie.get('movieInfo') or {}
                    return {
                        "title": infos.get('movieName'),
                        "releaseInfo": infos.get('releaseInfo'),
                    }
                movies_list += [item for item in (info(i) for i in data) if item.get("title")][:num]
            except Exception as e:
                logger.error(f"获取电影票房榜失败: {str(e)}")

        if web_movie_url or tv_urls:
            context = None
            page = None
            try:
                context = launch_browser_context(headless=True)
                page = context.new_page()
                page.goto(
                    'https://piaofang.maoyan.com/dashboard/web-heat',
                    wait_until='domcontentloaded',
                    timeout=60000,
                )

                current_date = datetime.datetime.now().strftime("%Y%m%d")
                if web_movie_url:
                    network_date = (
                        datetime.datetime.now() - datetime.timedelta(days=1)
                    ).strftime("%Y%m%d")
                    platform_names = {3: "腾讯视频", 2: "爱奇艺", 1: "优酷"}
                    for platform_type, platform_name in platform_names.items():
                        try:
                            path = (
                                "/encrypt/dashboard/webHeatNetData"
                                f"?showDate={network_date}&platformType={platform_type}"
                                "&dateType=0&rankType=0"
                            )
                            res = self.__get_browser_json(
                                page,
                                path,
                                f"网络电影榜（{platform_name}）",
                                allow_empty_status=True,
                            )
                            if not res.get("status"):
                                calendar_key = (
                                    "calendarNetYOUKU" if platform_type == 1 else "calendarNet"
                                )
                                last_date = (
                                    (res.get(calendar_key) or {}).get("selectMaxDate") or ""
                                ).replace("-", "")
                                if not last_date:
                                    continue
                                path = (
                                    "/encrypt/dashboard/webHeatNetData"
                                    f"?showDate={last_date}&platformType={platform_type}"
                                    "&dateType=0&rankType=0"
                                )
                                res = self.__get_browser_json(
                                    page, path, f"网络电影榜（{platform_name}）"
                                )
                            data = res.get('dataList', {}).get('list', [])
                            for movie in data[:num]:
                                title = movie.get('movieName') or movie.get('name')
                                if title:
                                    movies_list.append({
                                        "title": title,
                                        "releaseInfo": movie.get('releaseInfo'),
                                        "platformDesc": movie.get('platformDesc') or platform_name,
                                    })
                        except Exception as err:
                            logger.error(f"获取网络电影榜（{platform_name}）失败: {err}")

                for tv_url, tv_num in tv_urls:
                    try:
                        query = parse_qs(urlparse(tv_url).query, keep_blank_values=True)
                        series_type = query.get("seriesType", [""])[0]
                        platform_type = query.get("platformType", [""])[0] or "0"
                        path = (
                            "/encrypt/dashboard/webHeatData"
                            f"?showDate={current_date}&seriesType={series_type}"
                            f"&platformType={platform_type}"
                        )
                        res = self.__get_browser_json(
                            page,
                            path,
                            f"网播热度榜（类型 {series_type}，平台 {platform_type}）",
                        )
                        data = res.get('dataList', {}).get('list', [])

                        for item in data[:tv_num]:
                            infos = item.get('seriesInfo') or {}
                            title = infos.get('name')
                            if title:
                                tv_list.append({
                                    "title": title,
                                    "releaseInfo": infos.get('releaseInfo'),
                                    "platformDesc": infos.get('platformDesc'),
                                })
                    except Exception as err:
                        logger.error(f"获取网播热度榜失败: {err}")
            except Exception as e:
                logger.error(f"初始化猫眼浏览器请求失败: {str(e)}")
            finally:
                try:
                    if page:
                        page.close()
                    if context:
                        context.close()
                except Exception as err:
                    logger.debug(f"关闭猫眼浏览器失败: {err}")

        if tv_list:
            # 使用字典推导式和集合保持唯一性
            unique_dicts = {item['title']: item for item in tv_list}.values()
            # 转回列表形式
            tv_list = list(unique_dicts)

        if movies_list:
            movies_list = list({item['title']: item for item in movies_list}.values())

        return movies_list, tv_list

    @staticmethod
    def get_random_user_agent():
        user_agents = [
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        ]
        return random.choice(user_agents)

    @staticmethod
    def get_cookies():
        def page_handler(page) -> dict:
            """
            从 MoviePilot 浏览器上下文中读取猫眼下发的 Cookie。
            """
            cookies = page.context.cookies()
            logger.debug(f"maoyan cookie: {cookies}")
            return {c['name']: c['value'] for c in cookies}

        # 复用主程序的浏览器适配层，避免直接调用 Playwright 时浏览器可执行文件路径失配。
        context = launch_browser_context(headless=True)
        page = None
        try:
            page = context.new_page()
            page.goto('https://piaofang.maoyan.com')
            page.wait_for_load_state('networkidle', timeout=60000)
            return page_handler(page) or {}
        finally:
            if page:
                page.close()
            context.close()
