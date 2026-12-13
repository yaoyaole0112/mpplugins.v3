import unittest

from resourcedownload.local_approval_protocol import RULE_DEFAULTS, LocalApprovalError, policy


class PriorityDetailPolicyTests(unittest.TestCase):
    def test_policy_carries_coordinator_quality_fields_and_revision(self):
        configured = policy(
            [], 5, RULE_DEFAULTS,
            priority_groups={"电视剧|国产剧": "国产剧规则"},
            priority_group_fingerprints={"国产剧规则": "a" * 64},
            priority_detail_fields=["fps", "subtitles"],
        )
        self.assertEqual(configured["priority_detail_fields"], ["fps", "subtitles"])
        self.assertEqual(len(configured["revision"]), 64)

    def test_policy_rejects_unknown_or_unbound_detail_fields(self):
        with self.assertRaises(LocalApprovalError):
            policy(
                [], 5, RULE_DEFAULTS,
                priority_groups={"电视剧|国产剧": "国产剧规则"},
                priority_group_fingerprints={"国产剧规则": "a" * 64},
                priority_detail_fields=["cookies"],
            )
        with self.assertRaises(LocalApprovalError):
            policy([], 5, RULE_DEFAULTS, priority_detail_fields=["fps"])


if __name__ == "__main__":
    unittest.main()
