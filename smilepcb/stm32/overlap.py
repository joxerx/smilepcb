"""Overlap a disposable copy's cleanup with the ordered router's KiCad checks."""
import json
import shutil
import subprocess
import time

from smilepcb.keyboard_firmware import file_hashes
from smilepcb.process_ownership import inherited_group_fds
from smilepcb.stm32.context import STAGED_GENERATION_PROFILE


def snapshot(project, route):
    """Advertise a complete, immutable input, without claiming native acceptance."""
    pending = route / 'preparing'
    shutil.copytree(project, pending / 'project')
    (pending / 'result.json').write_text(json.dumps({
        'complete': False, 'generation_profile': STAGED_GENERATION_PROFILE,
        'hashes': file_hashes(pending / 'project'),
    }))
    pending.rename(route / 'early-input')


def matches(route):
    # A fallback may retain the same number of connections with different copper.
    decision = json.loads((route / 'result.json').read_bytes())
    if (decision['selected_path'] != 'ordered-native' or
            decision['generation_profile'] != STAGED_GENERATION_PROFILE or
            decision['independent']['pad_group_gaps']):
        return False
    source = route / 'early-input'
    recorded = json.loads((source / 'result.json').read_bytes())['hashes']
    return recorded == file_hashes(route / 'project') == file_hashes(source / 'project')


def require_release(stream):
    # EOF on parent cancellation must never be treated as acceptance.
    if stream.readline() != b'accepted\n':
        raise SystemExit('Discarded speculative cleanup')


class EarlyFinish:
    """The generator owns both processes. Only it can release the firmware gate."""

    def __init__(self, out, command, env, timeout):
        self.out, self.route = out, out / 'routed'
        self.command = list(command)
        self.command[3] = 'routed/early-input'
        self.command.append('--await-native')
        self.env, self.timeout = env, timeout
        self.child = None
        self.released = False

    def start_if_ready(self):
        if self.child is not None or not (self.route / 'early-input').is_dir():
            return
        self.started = time.monotonic()
        with (self.out / 'early-finish.log').open('x') as log:
            self.child = subprocess.Popen(
                self.command, cwd=self.out, env=self.env, pass_fds=inherited_group_fds(),
                stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)

    def finish(self, history, started):
        if self.child is None:
            return False
        if not matches(self.route) or self.child.poll() is not None:
            return False
        tick = time.monotonic()
        try:
            self.child.stdin.write(b'accepted\n')
            self.child.stdin.close()
            self.released = True
        except BrokenPipeError:
            return False
        (self.out / 'progress.json').write_text(json.dumps(
            dict(stage='complete', elapsed_s=tick-started)))
        code = self.child.wait(timeout=max(0, self.timeout - (tick-self.started)))
        if code:
            raise subprocess.CalledProcessError(code, self.command)
        trial = self.out / 'finished'
        result = json.loads((trial / 'result.json').read_bytes())
        if 'route_wait_s' not in result:
            raise ValueError('Speculative completion did not confirm route approval')
        if not result['complete'] or result['output_hashes'] != file_hashes(trial / 'project'):
            raise ValueError('Speculative completion output mismatch')
        (self.out / 'early-finish.log').rename(self.out / 'complete.log')
        # Charge shared wall time only once, to route.
        attempt = dict(stage='complete', status='passed', exit_code=0,
                       elapsed_s=time.monotonic()-tick, overlap_s=tick-self.started)
        (self.out / 'complete-attempt.json').write_text(json.dumps(attempt, indent=2))
        history.append(attempt)
        return True

    def close(self):
        if self.child is None:
            return
        if self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        if not self.child.stdin.closed:
            self.child.stdin.close()
        # Keep absolute KiCad and QMK paths valid for the accepted job.
        # Move only an aborted work directory, before the serial fallback.
        pending = self.out / 'finished'
        if not self.released and pending.is_dir():
            pending.rename(self.out / 'discarded-cleanup')
