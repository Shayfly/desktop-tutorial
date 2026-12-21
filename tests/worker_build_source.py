"""The worker's build step as one text, for the tests that read the worker's source (tool engine PR 1).

The gate install was inline in `worker_tasks._run_live_build_job`; it now lives in `BuildGates.install`, called once
from there. A test that asks "does the worker install X before the build" must still read one text in the order the
worker runs it, so this returns `_run_live_build_job`'s source with that one call replaced by the install's body
(without its docstring and its final `return`). It raises if the call is not there exactly once: a test can never pass
on a text that lost the gates."""
import inspect

from omni_prod import worker_tasks

CALL = 'build_prompt = BuildGates.install('


def install_body() -> str:
    src = inspect.getsource(worker_tasks.BuildGates.install)
    start = src.index('"""', src.index('"""') + 3) + 3          # after the docstring
    end = src.rindex('        return build_prompt')
    body = src[start:end].strip('\n')
    if not body:
        raise AssertionError('BuildGates.install has no body')
    return body + '\n'


def worker_build_source() -> str:
    src = inspect.getsource(worker_tasks._run_live_build_job)
    if src.count(CALL) != 1:
        raise AssertionError(f'_run_live_build_job must call BuildGates.install exactly once, found {src.count(CALL)}')
    at = src.index(CALL)
    line_start = src.rindex('\n', 0, at) + 1
    call_end = src.index(')\n', at) + 2                          # the call spans two lines; it ends at the first ')\n'
    return src[:line_start] + install_body() + src[call_end:]
