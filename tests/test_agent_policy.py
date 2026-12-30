"""Focused checks for the explicit agent invocation policy."""
import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class AgentPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent_config = yaml.safe_load((ROOT / "agents/openai.yaml").read_text(encoding="utf-8"))
        cls.manifest = json.loads((ROOT / "skill-package.json").read_text(encoding="utf-8"))
        cls.readme = (ROOT / "agents/README.md").read_text(encoding="utf-8").lower()

    def test_implicit_invocation_is_disabled_as_a_boolean(self):
        value = self.agent_config["policy"]["allow_implicit_invocation"]
        self.assertIs(value, False)

    def test_default_prompt_explicit_key_matches_package_manifest(self):
        prompt = self.agent_config["interface"]["default_prompt"]
        keys = re.findall(r"\$([A-Za-z0-9_-]+)", prompt)
        self.assertEqual(keys, [self.manifest["skill_name"]])

    def test_readme_explains_explicit_selection_and_authorization_boundary(self):
        for host in ("claude code", "copilot cli", "hermes", "openclaw", "opencode", "pi"):
            with self.subTest(host=host):
                self.assertIn(host, self.readme)

        for instruction in (
            "select the skill",
            "skill.md",
            "verified facts",
            "approved destination",
            "billing",
            "sending",
        ):
            with self.subTest(instruction=instruction):
                self.assertIn(instruction, self.readme)

        self.assertRegex(self.readme, r"select(?:ing)? (?:the|this) skill.{0,180}(?:does not|doesn't|does not itself).{0,100}(?:authorize|authorise)")


if __name__ == "__main__":
    unittest.main()
