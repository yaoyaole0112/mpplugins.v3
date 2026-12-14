from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock

from test_v3_share_queue_lifecycle import _method


class TestV3LifeStorageLookup(TestCase):
    """
    验证生活事件通过 115 客户端核验来源文件，不走通用存储路由
    """

    def setUp(self) -> None:
        """
        加载真实查询方法并隔离 115 网络请求
        """
        self.path = Path(__file__).resolve().parents[1] / "helper/life/client.py"
        self.client = MagicMock()
        self.config = MagicMock()
        self.config.get_ios_ua_app.return_value = {"app": "test"}
        self.namespace = {
            "configer": self.config,
            "check_response": MagicMock(),
        }
        self.method = _method(
            self.path, "_p115_item_exists", self.namespace
        )
        self.monitor = MagicMock()
        self.monitor._client = self.client
        self.monitor._p115_item_exists = self.method.__get__(
            self.monitor, type(self.monitor)
        )

    def test_returns_true_for_matching_file_id(self) -> None:
        """
        仅目标文件 ID 命中时报告文件仍存在
        """
        self.client.fs_file_skim.return_value = {
            "state": True,
            "data": [{"file_id": "123"}],
        }

        self.assertTrue(self.monitor._p115_item_exists("123"))
        self.client.fs_file_skim.assert_called_once_with("123", app="test")
        self.namespace["check_response"].assert_called_once()

    def test_returns_false_for_empty_successful_result(self) -> None:
        """
        成功返回空列表代表来源文件已不存在
        """
        self.client.fs_file_skim.return_value = {"state": True, "data": []}

        self.assertFalse(self.monitor._p115_item_exists("123"))

    def test_rejects_invalid_response_without_claiming_absence(self) -> None:
        """
        响应格式异常时抛出错误，调用方可保守保留本地文件
        """
        self.client.fs_file_skim.return_value = {"state": True}

        with self.assertRaisesRegex(RuntimeError, "有效文件列表"):
            self.monitor._p115_item_exists("123")

    def test_propagates_115_query_failure(self) -> None:
        """
        查询失败不被误判为文件已删除
        """
        self.client.fs_file_skim.side_effect = RuntimeError("115 unavailable")

        with self.assertRaisesRegex(RuntimeError, "115 unavailable"):
            self.monitor._p115_item_exists("123")
