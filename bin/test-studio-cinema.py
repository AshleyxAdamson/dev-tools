"""Use sparse test files in a private, disposable library."""
from pathlib import Path
import runpy
import tempfile
import unittest

hook = runpy.run_path(str(Path(__file__).with_name("studio-cinema")))
add = hook["import_movie"]


class Completion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.src = self.home / "Downloads"
        self.lib = self.home / "Movies" / "Studio Cinema"
        self.lib.mkdir(parents=True)
        self.src.mkdir()

    def movie(self, name):
        path = self.src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.truncate(101 * 1024**2)
        return path

    def run_hook(self, name):
        return add(self.home, str(self.src), name)

    def test_single_and_retry(self):
        src = self.movie("New.Movie.2024.1080p.BluRay.mkv")
        self.movie("Unrelated.1999.mkv")
        self.assertEqual(self.run_hook(src.name), 1)
        dest = self.lib / "New Movie (2024)/New Movie (2024).mkv"
        self.assertTrue(dest.samefile(src))
        self.assertEqual(self.run_hook(src.name), 0)
        self.assertEqual(len(list(self.lib.rglob("*.mkv"))), 1)
        self.assertEqual(src.stat().st_nlink, 2)

    def test_folder(self):
        main = self.movie("Film/Disc/Film (2021) 1080p.mp4")
        for extra in ("Samples/Short.mkv", "Movie.sample.mkv", "a.mkv.part", "Series.S02E01.mp4",
                      "Series.S02E01E02.mp4", "Series (S02E01).mp4", "Series.S02/First.mkv",
                      "Series.Season-3/First.mkv", "Series.1x01x02.mp4", "index.txt"):
            self.movie("Film/" + extra)
        (self.src / "Film/tiny.mkv").touch()
        self.assertEqual(self.run_hook("Film"), 1)
        self.assertTrue(next(self.lib.rglob("*.mp4")).samefile(main))

    def test_release_group_and_bracket_title(self):
        group = self.movie("[Group] Movie.2000.1080p.mkv")
        numeric = self.movie("[x265] 1917.2019.1080p.mkv")
        bracket = self.movie("[REC] (2007) 1080p.mkv")
        self.assertEqual(self.run_hook(group.name), 1)
        self.assertEqual(self.run_hook(numeric.name), 1)
        self.assertEqual(self.run_hook(bracket.name), 1)
        self.assertTrue((self.lib / "Movie (2000)/Movie (2000).mkv").samefile(group))
        self.assertTrue((self.lib / "1917 (2019)/1917 (2019).mkv").samefile(numeric))
        self.assertTrue((self.lib / "REC (2007)/REC (2007).mkv").samefile(bracket))

    def test_boundaries(self):
        other = self.movie("Secret.mkv")
        (self.src / "link.mkv").symlink_to(other)
        (self.src / "folder").symlink_to(self.home)
        for name in ("", ".", "..", "../Downloads", str(other), "link.mkv", "folder", "Test.mkv.part"):
            self.assertEqual(self.run_hook(name), 0)
        self.assertEqual(add(self.home, str(self.home), other.name), 0)
        (self.lib / "Secret").symlink_to(self.src)
        with self.assertRaises(ValueError):
            self.run_hook(other.name)
        self.assertEqual(other.stat().st_nlink, 1)

    def test_collision(self):
        first = self.movie("Film.2020.1080p.mkv")
        second = self.movie("Film.2020.720p.mkv")
        self.assertEqual(self.run_hook(first.name), 1)
        with self.assertRaises(FileExistsError):
            self.run_hook(second.name)
        self.assertTrue(next(self.lib.rglob("*.mkv")).samefile(first))
        self.assertEqual(second.stat().st_nlink, 1)


if __name__ == "__main__":
    unittest.main()
