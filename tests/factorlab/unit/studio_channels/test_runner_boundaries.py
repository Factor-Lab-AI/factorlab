"""Exercise runner error handling with in-memory pipes, never a real process."""

from types import SimpleNamespace
from unittest.mock import Mock

from factorlab.jobs import channels, channels_runner as runner


def test_early_pipe_shutdown_closes_all_streams(monkeypatch, tmp_path):
    proc = Mock()
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        pipe.close.side_effect = OSError
        pipe.fileno.side_effect = OSError
    proc.stdin.write.side_effect = BrokenPipeError
    proc.poll.return_value = 1
    popen = Mock(return_value=proc)
    monkeypatch.setattr(runner, "subprocess", SimpleNamespace(Popen=popen, PIPE=-1))
    monkeypatch.setattr(runner, "_kill_group", Mock())
    result = runner.run(["fake"], input_bytes=b"{}", cwd=str(tmp_path), env={}, timeout_s=1)
    assert result == runner.RunResult(1, b"", b"", False, False)
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        pipe.close.assert_called_once_with()
    assert popen.call_args.kwargs["shell"] is False


def test_overflow_terminates_a_process_that_does_not_exit(monkeypatch, tmp_path):
    proc = Mock()
    proc.poll.side_effect = [None, None, -9]
    proc.wait.side_effect = [runner.subprocess.TimeoutExpired("fake", 2), -9]
    proc.stdout.fileno.return_value = 1
    proc.stderr.fileno.return_value = 2
    reads = {1: iter([b"overflow", b""]), 2: iter([b""])}
    monkeypatch.setattr(runner, "os", SimpleNamespace(read=lambda fd, n: next(reads[fd])))
    monkeypatch.setattr(runner, "subprocess", SimpleNamespace(
        Popen=lambda *a, **kw: proc, PIPE=-1, TimeoutExpired=runner.subprocess.TimeoutExpired
    ))
    # Run the pipe operations before poll, regardless of thread scheduling.
    def immediate(*, target, args=(), daemon):
        return SimpleNamespace(start=lambda: target(*args), join=lambda timeout: None)
    monkeypatch.setattr(runner, "threading", SimpleNamespace(Thread=immediate, Event=runner.threading.Event))
    terminate = Mock()
    monkeypatch.setattr(runner, "_kill_group", terminate)
    result = runner.run(["fake"], input_bytes=None, cwd=str(tmp_path), env={}, timeout_s=1,
                        stdout_limit=3)
    assert result == runner.RunResult(-9, b"ove", b"", False, True)
    terminate.assert_called_once_with(proc)
    proc.kill.assert_called_once_with()


def test_command_cannot_shadow_a_discovered_provider(monkeypatch):
    stub = dict(provider="LAB", name="prior", mode="cli", installed=True,
                models=[], revision="a"*64, description="synthetic")
    monkeypatch.setattr(channels.channels_cli, "discover", lambda *_: [stub])
    monkeypatch.setattr(channels, "_load_commands", lambda: [dict(provider="LAB")])
    monkeypatch.setattr(channels, "_command_record", lambda s: s)
    row, = channels.catalog()
    assert row["mode"] == "cli"
