"""The image copies its modules one by one: a new module left out of the Dockerfile only fails on the NAS."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Dockerfile(unittest.TestCase):
    def test_every_module_is_copied(self):
        with open(os.path.join(HERE, "Dockerfile")) as f:
            copied = set(re.findall(r"[\w.]+\.py", "".join(l for l in f if l.startswith("COPY"))))
        modules = {n for n in os.listdir(HERE) if n.endswith(".py")}
        self.assertEqual(modules - copied, set())


if __name__ == "__main__":
    unittest.main()
