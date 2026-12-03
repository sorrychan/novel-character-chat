"""로컬 임베딩 모델을 감싼다. 외부 임베딩 API는 쓰지 않는다."""
import numpy as np

# 세 후보를 우리 원문으로 비교해서 골랐다(docs/experiments.md 2026-12-03).
# 이 모델은 질문 쪽에만 지시문을 붙인다. 모델 카드의 dtype="auto"는 맥에서 bf16 문제를 피하려고 쓰지 않는다.
EMBEDDING_MODEL = "microsoft/harrier-oss-v1-270m"
EMBEDDING_QUERY_KWARGS = {"prompt_name": "web_search_query"}


class LocalEmbedder:
    def __init__(
        self,
        model_name: str,
        query_kwargs: dict | None = None,
        model_kwargs: dict | None = None,
    ) -> None:
        # 여기서 import하는 이유: sentence-transformers(PyTorch)는 불러오는 데만 몇 초가 걸린다.
        # 임베딩을 쓰지 않는 테스트와 스크립트까지 느려지지 않게 한다.
        from sentence_transformers import SentenceTransformer

        self.name = model_name  # 임베딩을 저장해 둘 때 어느 모델로 만든 것인지 구분하는 데 쓴다
        self._model = SentenceTransformer(model_name, model_kwargs=model_kwargs or {})
        # 모델에 따라 질문 쪽에만 지시문(prompt)을 붙여야 한다. 문서 쪽은 그대로 넣는다.
        self._query_kwargs = query_kwargs or {}

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._encode(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([text], **self._query_kwargs)[0]

    def _encode(self, texts: list[str], **kwargs) -> np.ndarray:
        # normalize_embeddings=True: 벡터 길이를 1로 맞춰 내적만으로 코사인 유사도를 구한다.
        # 진행 막대를 끈다. 질문 하나를 임베딩할 때마다 막대가 찍혀서 터미널 대화 화면을 덮어썼다.
        vectors = self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False, **kwargs)
        # 반정밀도(bf16)로 도는 모델도 있어서 비교 계산은 float32로 통일한다.
        return np.asarray(vectors, dtype=np.float32)
