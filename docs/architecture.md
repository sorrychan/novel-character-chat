# 구조

지금 어디까지 만들었고 데이터가 어떻게 흐르는지 한눈에 보는 문서다. 단계가 끝날 때마다 고친다.
아직 만들지 않은 부분은 "예정"이라고 적는다.

마지막 갱신: 2026-12-03 (대화 API까지)

## 전체 흐름

```mermaid
flowchart TD
    subgraph 원문["원문 준비 (완료)"]
        RAW["data/raw/<br/>동백꽃, 홈즈 원문"] --> SPLIT["문단 정리<br/>split_sherlock.py<br/>clean_dongbaekkot.py"]
        ANN["data/annotations/<br/>동백꽃 잘린 줄 100곳의<br/>붙임·띄움 판단"] --> SPLIT
        SPLIT --> PARAS["data/processed/<br/>문단 한 줄씩"]
        PARAS --> CHUNK["chunking.py"]
        CHUNK --> EC["추출용 청크<br/>1,500단어, 겹침 없음"]
        CHUNK --> RC["검색용 청크<br/>250단어, 1문단 겹침"]
    end

    subgraph 추출["메타 정보 추출 (예정, 12/2)"]
        EC --> EXT["청크마다 LLM 호출"]
        EXT --> VAL["Pydantic 검증<br/>schemas.py (완료)"]
        VAL --> MERGE["청크 결과 병합"]
        MERGE --> CJ["characters.json"]
    end

    subgraph 챗봇["캐릭터 챗봇 (완료)"]
        RC --> EMB["로컬 임베딩<br/>harrier-oss-v1-270m"]
        EMB --> RAG["원문 검색<br/>상위 3개 + 앞뒤 1문단"]
        CJ --> PERSONA["페르소나<br/>persona.py (코드로 조립)"]
        PERSONA --> ENGINE["대화 엔진"]
        RAG --> ENGINE
        RECENT["최근 대화"] --> ENGINE
        SUMMARY["대화 요약<br/>밀려난 대화를 모아<br/>이전 요약에 합침"] --> ENGINE
    end

    subgraph 평가["평가 (예정, 12/4)"]
        Q["질문 20개"] --> RUN["답변 생성<br/>SMALL / LARGE"]
        ENGINE --> RUN
        RUN --> HUMAN["사람 채점<br/>(모델·구성 가림)"]
        RUN --> JUDGE["LLM judge"]
        HUMAN --> TABLE["비교표"]
        JUDGE --> TABLE
    end

    API["FastAPI<br/>POST /chat, /chat/stream(SSE)"] --> ENGINE
    ENGINE --> DB[("SQLite<br/>대화 기록")]
    APP["Flutter 채팅 화면 (예정, 12/5)"] --> API
    PROVIDER["providers/<br/>Provider 인터페이스 (완료)<br/>generate, stream"]
    EXT -.-> PROVIDER
    ENGINE -.-> PROVIDER
    RUN -.-> PROVIDER
    JUDGE -.-> PROVIDER
```

점선은 "LLM을 부를 때 반드시 Provider를 거친다"는 뜻이다.

## 지금 있는 데이터 구조

```mermaid
classDiagram
    class Settings {
        SecretStr anthropic_api_key
        str model_small
        str model_large
        str model_judge
    }
    class Chunk {
        str source
        int index
        int para_start
        int para_end
        str text
        word_count()
    }
    class Message {
        role: user | assistant
        str content
    }
    class LLMResponse {
        str text
        str model
        int input_tokens
        int output_tokens
        float elapsed_sec
    }
    class Provider {
        <<abstract>>
        generate(model, system, messages, max_tokens) LLMResponse
    }
    class AnthropicProvider
    class FakeProvider {
        list calls
    }
    class ExtractionResult {
        list~Character~ characters
        list~Fact~ world
        list~Event~ events
    }
    class Character {
        str name
        list~str~ aliases
        list~Fact~ appearance
        list~Fact~ personality
        list~Fact~ speech_style
        list~Fact~ inner_feelings
        list~Evidence~ speech_examples
        list~Relationship~ relationships
    }
    class Fact {
        str text
        basis: 사실 | 화자의 판단 | 추론
        list~Evidence~ evidence
    }
    class Evidence {
        str quote
        int para
    }
    class Event {
        str summary
        list~str~ participants
        list~Evidence~ evidence
    }
    class Relationship {
        str target
        Fact description
    }
    ExtractionResult *-- Character
    ExtractionResult *-- Fact
    ExtractionResult *-- Event
    Character *-- Fact
    Character *-- Relationship
    Relationship *-- Fact
    Fact *-- Evidence
    Event *-- Evidence
    Evidence ..> Chunk : 문단 번호로 원문을 가리킨다
    Provider <|-- AnthropicProvider
    Provider <|-- FakeProvider
    Provider ..> Message : 받는다
    Provider ..> LLMResponse : 돌려준다
    AnthropicProvider ..> Settings : 키를 읽는다
```

## 모델 역할

| 설정 이름 | 모델 | 쓰는 곳 |
|---|---|---|
| `MODEL_SMALL` | claude-haiku-5-5 | 비교 대상(작은 모델), 개발 중 확인과 스모크 테스트 |
| `MODEL_LARGE` | claude-sonnet-5-5 | 비교 대상(큰 모델) |
| `MODEL_JUDGE` | claude-opus-5-5 | 채점. 비교 대상보다 상위 모델 |

## 예정된 실험 (자세한 내용은 experiments.md)

- 검색용 청크 크기: 150 / 250 / 400단어
- 홈즈에게 한국어로 묻기: 검색, 생성, 번역 손실
- 메모리 구성 비교: 점순이 4구성, 홈즈 2구성
