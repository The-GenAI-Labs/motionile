from collections.abc import Sequence

from motionile.engine.ai.llm.models import CallContext, Embedder, LlmError, Tracer
from motionile.engine.ai.llm.usage import estimate_tokens


class TracedEmbedder:
    def __init__(self, inner: Embedder, tracer: Tracer) -> None:
        self._inner = inner
        self._tracer = tracer

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def dimensions(self) -> int:
        return self._inner.dimensions

    async def embed(self, texts: Sequence[str], context: CallContext) -> list[list[float]]:
        tokens = sum(estimate_tokens(text) for text in texts)
        span = self._tracer.span(context, f"embed.{context.stage}", f"{len(texts)} texts, about {tokens} tokens")
        try:
            vectors = await self._inner.embed(texts, context)
        except LlmError as error:
            span.fail(error.code.value)
            raise
        else:
            span.set_output(f"{len(vectors)} vectors of {self._inner.dimensions} dimensions")
            return vectors
        finally:
            span.end()
