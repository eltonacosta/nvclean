"""Portable regression of cleanup only, not a substitute for Windows pipe test."""
import errno
import unittest
from stdio_tests import close_exited_pipe


class Pipe:
    def __init__(self, error=None):
        self.error = error
        self.calls = 0

    def close(self):
        self.calls += 1
        if self.error:
            raise OSError(self.error, "fictitious closed/dead pipe")


class CleanupTests(unittest.TestCase):
    def test_closed_pipe_errors_after_process_exit(self):
        for error in (None, errno.EINVAL, errno.EPIPE, errno.EBADF):
            pipe = Pipe(error)
            close_exited_pipe(pipe)
            self.assertEqual(pipe.calls, 1)
        close_exited_pipe(None)

    def test_unrelated_errors_are_not_hidden(self):
        with self.assertRaises(OSError):
            close_exited_pipe(Pipe(errno.EACCES))


if __name__ == '__main__':
    unittest.main()
