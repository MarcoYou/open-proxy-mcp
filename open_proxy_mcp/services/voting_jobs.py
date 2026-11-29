"""Short-lived page work that survives a disconnected portfolio tool call."""
import asyncio
from contextvars import Context
from dataclasses import dataclass
from secrets import token_urlsafe
import time


@dataclass
class PageJob:
    batch: str
    signature: str
    task: asyncio.Task
    finishing: bool
    retry_at: float = 0


# One event loop per serving process. The caller verifies ownership of batch before lookup.
_jobs: dict[str, PageJob] = {}
_LIMIT = 12
_WAIT = 22
_RESUME_WAIT = 25


async def page_result(batch, signature="", run=None, resume="", finishing=False):
    if resume:
        job = _jobs.get(resume)
        if not job or job.batch != batch:
            raise ValueError("이 연결에서 수집 작업을 찾을 수 없습니다. 같은 비교번호로 미완료 회사를 다시 조회하세요.")
        handle = resume
    else:
        existing = next((k for k, v in _jobs.items() if v.batch == batch and v.signature == signature), None)
        if existing:
            handle, job = existing, _jobs[existing]
        else:
            if len(_jobs) >= _LIMIT or sum(j.batch == batch for j in _jobs.values()) >= 3:
                raise ValueError("현재 수집 중인 작업의 결과를 먼저 확인한 뒤 다음 회사를 요청하세요.")
            handle = token_urlsafe(12)
            loop = asyncio.get_running_loop()

            async def worker():
                async with asyncio.timeout(90 * 60):
                    while True:
                        result, delay = await run()
                        if not delay:
                            return result
                        job.retry_at = time.monotonic() + delay
                        await asyncio.sleep(delay)
                        job.retry_at = 0

            task = loop.create_task(worker())
            job = _jobs[handle] = PageJob(batch, signature, task, finishing)

            def release(finished):
                if not finished.cancelled():
                    finished.exception()  # Observe abandoned failures without logging request data.
                loop.call_later(300, _jobs.pop, handle, None, context=Context())

            task.add_done_callback(release, context=Context())
    wait = _RESUME_WAIT if resume else _WAIT
    # Short server backoffs fit inside a host request. Long quota resets still return promptly.
    if not job.task.done() and job.retry_at - time.monotonic() < wait:
        await asyncio.wait({job.task}, timeout=wait)
    if job.task.done():
        try:
            return handle, job.task.result(), 0
        except (TimeoutError, ValueError) as error:
            raise ValueError("수집 대기 시간이 끝났습니다. 같은 비교번호로 미완료 회사를 이어서 조회하세요.") from error
        finally:
            _jobs.pop(handle, None)
    return handle, None, max(0, int(job.retry_at - time.monotonic()))
