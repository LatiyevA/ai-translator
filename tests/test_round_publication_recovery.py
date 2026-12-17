"""Round 40: a publication killed after it committed no longer blocks outputs the user changed afterwards."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf

from ai_translator.publication import recover_outputs, write_outputs

WORKER = """
import os
import sys
from pathlib import Path
from ai_translator import publication
book, glossary = map(Path, sys.argv[1:])
atomic_text = publication._atomic_text
def crash(path, content, owner):
    atomic_text(path, content, owner)
    if isinstance(content, str) and '"committed": true' in content:
        # Killed after the commit, before the sidecars are cleaned up.
        os._exit(93)
publication._atomic_text = crash
publication.write_outputs([(path, lambda out: out.write_text("new", encoding="utf-8")) for path in (book, glossary)],
                          True)
"""


@skipIf(os.name == "nt", "the worker relies on POSIX process exit codes")
class CommittedPublicationTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.book = self.directory / "book.ru.txt"
        self.glossary = self.directory / "book.glossary.json"
        for path in (self.book, self.glossary):
            path.write_text("old", encoding="utf-8")
        environment = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
        killed = subprocess.run([sys.executable, "-c", WORKER, str(self.book), str(self.glossary)],
                                check=False, timeout=30, env=environment)
        self.assertEqual(killed.returncode, 93)
        self.assertEqual([path.read_text(encoding="utf-8") for path in (self.book, self.glossary)], ["new", "new"])

    def leftovers(self) -> list[str]:
        return sorted(path.name for path in self.directory.rglob("*") if "ai-translator" in path.name
                      and not path.name.endswith(".lock"))

    def test_an_output_saved_by_an_editor_after_the_commit_is_kept_and_the_sidecars_are_cleared(self):
        self.assertTrue(self.leftovers())
        # Editors save by writing a new file and renaming it over the old one.
        edited = self.directory / "edited.tmp"
        edited.write_text("edited", encoding="utf-8")
        edited.replace(self.glossary)
        recover_outputs([self.book, self.glossary])
        self.assertEqual(self.glossary.read_text(encoding="utf-8"), "edited")
        self.assertEqual(self.book.read_text(encoding="utf-8"), "new")
        self.assertEqual(self.leftovers(), [])
        # The glossary editor saves the glossary alone, which now works again.
        write_outputs([(self.glossary, lambda out: out.write_text("saved", encoding="utf-8"))], True)
        self.assertEqual(self.glossary.read_text(encoding="utf-8"), "saved")

    def test_a_book_moved_to_a_reader_after_the_commit_does_not_block_the_next_run(self):
        moved = self.directory / "reader.txt"
        self.book.replace(moved)
        write_outputs([(path, lambda out: out.write_text("again", encoding="utf-8"))
                       for path in (self.book, self.glossary)], True)
        self.assertEqual(moved.read_text(encoding="utf-8"), "new")
        self.assertEqual([path.read_text(encoding="utf-8") for path in (self.book, self.glossary)],
                         ["again", "again"])
        self.assertEqual(self.leftovers(), [])

    def test_an_untouched_committed_publication_is_still_finished_quietly(self):
        recover_outputs([self.book, self.glossary])
        self.assertEqual([path.read_text(encoding="utf-8") for path in (self.book, self.glossary)], ["new", "new"])
        self.assertEqual(self.leftovers(), [])
