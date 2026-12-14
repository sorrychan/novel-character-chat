# 구조

지금 어디까지 만들었고 데이터가 어떻게 흐르는지 한눈에 보는 문서다. 단계가 끝날 때마다 고친다.
아직 만들지 않은 부분은 "예정"이라고 적는다.

마지막 갱신: 2026-12-04 (답을 내보내기 전의 검사까지)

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

    subgraph 추출["메타 정보 추출 (완료)"]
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
        ENGINE --> GUARD["내보내기 전 검사<br/>guard.py<br/>코드 검사(항상) + LLM 검사(기본 끔)"]
        GUARD -- "걸리면 버리고<br/>한 번 다시 받음" --> ENGINE
        RAG --> ENGINE
        RECENT["최근 대화"] --> ENGINE
        SUMMARY["대화 요약<br/>밀려난 대화를 모아<br/>이전 요약에 합침"] --> ENGINE
    end

    subgraph 평가["평가 (점순이: 사람 채점과 judge, 홈즈: judge만 참고용)"]
        Q["질문 20개"] --> RUN["답변 생성<br/>SMALL / LARGE"]
        ENGINE --> RUN
        RUN --> HUMAN["사람 채점<br/>(모델·구성 가림)"]
        RUN --> JUDGE["LLM judge"]
        HUMAN --> TABLE["비교표"]
        JUDGE --> TABLE
    end

    API["FastAPI<br/>POST /chat, /chat/stream(SSE)"] --> ENGINE
    GUARD -- "통과한 답만" --> API
    ENGINE --> DB[("PostgreSQL<br/>대화 기록")]
    APP["채팅 화면<br/>서버의 / (chat.html)"] --> API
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
        int thinking_tokens
        list~str~ block_types
        str stop_reason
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

## 답을 내보내기 전의 검사

작은 모델이 가끔 캐릭터로 말한 뒤에 답을 검토하는 글("Wait—I should not invent facts...")을 본문에 이어 쓴다.
울타리 질문에서 150번 중 7번이었다(experiments.md 12/4). 페르소나에 규칙 한 줄("답에는 네가 하는 말과 몸짓만 적는다…")을 넣어 줄였고,
그래도 남는 것을 막으려고 엔진이 답을 내보내기 전에 검사한다.

- 코드 검사(`check_jeomsun`): 두 가지를 본다. 답에 한글이 아닌 글자(로마자, 다른 나라 글자, 한자)가 있으면 걸린다(`check_only_hangul`, "AI" 한 낱말은 허용). 답에 "점순네"가 있어도 걸린다. 점순이가 제 집을 그 이름으로 부를 리 없어서다(12/5). 점순이의 규칙이라 엔진을 만드는 쪽(API, CLI)이 넣어 준다.
- 서버와 CLI는 기록의 인칭을 인물의 눈으로 옮긴 페르소나를 쓴다(`prompts.VIEW_SHIFTS`, `build_persona(view=...)`). 평가 실행기는 옮기지 않은 페르소나를 쓴다.
- LLM 검사(`check_with_llm`): 작은 모델에게 "인물 밖의 글이 섞였는지"만 묻는다. 엔진의 `guard_model`을 줘야 켜진다. 판정을 읽지 못하면 걸린 것으로 친다.
- 걸리면 답 전체를 버리고 같은 프롬프트로 한 번 다시 받는다. 두 번 다 걸리면 미리 써 둔 말(`FALLBACK_REPLY`)을 내보낸다.
- 평가 실행기는 검사를 넣지 않는다. 모델이 낸 답 그대로를 채점한다.
- 이 검사가 보장하는 것은 "규칙에 걸리는 답은 나가지 않는다"까지다.

스트리밍에서는 답을 다 모으지 않고, 검사를 통과한 데까지만 흘려보낸다. 걸리면 `retract`를 보낸다.

```mermaid
sequenceDiagram
    participant APP as 화면
    participant API as /chat/stream
    participant ENGINE as 대화 엔진
    participant LLM as 모델
    APP->>API: 말
    API-->>APP: start
    ENGINE->>LLM: 답 요청
    LLM-->>ENGINE: 글자 조각
    ENGINE-->>APP: text (낱말이 끝난 데까지, 검사 통과분만)
    LLM-->>ENGINE: 한글이 아닌 글자가 든 조각
    Note over ENGINE: 걸림. 연결을 끊고 답을 버린다
    ENGINE-->>APP: retract
    Note over APP: 말풍선을 지우고 "..." 표시
    ENGINE->>LLM: 같은 프롬프트로 다시 요청
    LLM-->>ENGINE: 글자 조각
    ENGINE-->>APP: text ...
    ENGINE-->>APP: done
```

| 이벤트 | 내용 | 화면에서 할 일 |
|---|---|---|
| `start` | `conversation_id` | 대화 번호를 기억한다 |
| `text` | `text` | 말풍선에 이어 붙인다 |
| `retract` | 없음 | 이번 답으로 받은 글자를 지우고 "입력 중"으로 바꾼다. 한 답에 많아야 두 번 온다 |
| `done` | 토큰 수, 시간 | 답이 끝났다. 버린 답의 토큰은 들어 있지 않다 |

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
