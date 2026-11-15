import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from weakref import WeakKeyDictionary

from motionile.modules.skills.exceptions import SkillValidationBusyError, SkillValidationTimeoutError
from motionile.modules.skills.user_domain import VALIDATION_CONCURRENCY, VALIDATION_TIMEOUT_SECONDS


class ValidationGate:
    def __init__(self, slots: int, timeout_seconds: float) -> None:
        self._slots = slots
        self._timeout = timeout_seconds
        self._executor = ThreadPoolExecutor(max_workers=slots, thread_name_prefix="skill-validation")
        self._semaphores: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        semaphore = self._semaphores.get(loop)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._slots)
            self._semaphores[loop] = semaphore
        return semaphore

    @staticmethod
    def _finished(semaphore: asyncio.Semaphore, future: asyncio.Future[Any]) -> None:
        semaphore.release()
        if not future.cancelled():
            future.exception()

    async def _acquire(self) -> asyncio.Semaphore:
        semaphore = self._semaphore()
        try:
            async with asyncio.timeout(self._timeout):
                await semaphore.acquire()
        except TimeoutError as error:
            raise SkillValidationBusyError from error
        return semaphore

    async def limit[ResultT](self, work: Callable[[], Awaitable[ResultT]]) -> ResultT:
        semaphore = await self._acquire()
        try:
            async with asyncio.timeout(self._timeout):
                return await work()
        except TimeoutError as error:
            raise SkillValidationTimeoutError from error
        finally:
            semaphore.release()

    async def run[ResultT](self, work: Callable[[], ResultT]) -> ResultT:
        semaphore = await self._acquire()
        future = asyncio.get_running_loop().run_in_executor(self._executor, work)
        future.add_done_callback(lambda done: self._finished(semaphore, done))
        try:
            return await asyncio.wait_for(asyncio.shield(future), self._timeout)
        except TimeoutError as error:
            raise SkillValidationTimeoutError from error


VALIDATION_GATE = ValidationGate(VALIDATION_CONCURRENCY, VALIDATION_TIMEOUT_SECONDS)
