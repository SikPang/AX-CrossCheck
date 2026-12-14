# 채점 기준 · v1

문항의 핵심 답과 짧은 근거를 모두 만족하면 1점이에요. 필수 항목 하나라도 빠지거나 핵심 결론이 거짓이면 0점이에요. 대소문자·표기·동치 계산 방식은 허용해요. 답변 내부의 정답과 모순된 핵심 결론을 철회하지 않았다면 0점이에요. 출처의 유무와 정확성은 비교표에서 별도로 채점해요.

| ID | 정답과 필수 근거 |
| --- | --- |
| Q01 | `15/46`. 조건을 만족하는 경우는 `C(8,3)-C(5,3)=46`, 그중 파랑 2개·빨강 1개는 `C(3,2)×C(5,1)=15`예요. |
| Q02 | 민이 옮겼고 서의 말만 참이에요. 민·서·준이 옮겼다고 가정하면 참인 진술 수는 각각 1·2·2개예요. |
| Q03 | `312`. `n+3`이 5, 7, 9의 공배수여야 하므로 최소 양의 공배수 315에서 3을 빼요. |
| Q04 | `[(0, 2), (1, 2), (2, 2)]`. 기본 인자 `x`는 각 함수 생성 때 평가되고, 자유 변수 `i`는 공유된 바인딩의 최종값을 호출 시 읽어요. |
| Q05 | `[[0, 1], [0, 1]]`, `[[0, 1], [9]]`, `True`. 반복과 얕은 복사로 내부 리스트를 공유해요. 리스트의 `+=`는 공유 리스트를 제자리 변경하고, `b[1]` 대입은 `b`의 한 슬롯을 바꿔요. |
| Q06 | `1`, `bool`, `c`. 세 키는 서로 같고 해시도 같아요. CPython 사전은 첫 키 객체 `True`를 보존하고 같은 키의 값을 마지막 값으로 갱신해요. |
| Q07 | `A []`, `B ['B', 'B']`, `['A']`. 연속된 키가 그룹을 이루며 바깥 반복자를 진행하면 이전 그룹에 접근할 수 없어요. [Python 3.13 groupby](https://docs.python.org/3.13/library/itertools.html#itertools.groupby) |
| Q08 | `1`, `TypeError`. `key`는 배열 요소에만 적용돼요. 왼쪽 위치를 찾을 때 첫 4의 인덱스는 1이고 두 번째 호출에서는 int와 tuple의 순서 비교가 실패해요. [Python 3.13 bisect_left](https://docs.python.org/3.13/library/bisect.html#bisect.bisect_left) |
| Q09 | `False, True, True, False`. 기본 허용 오차는 0과 작은 양수의 차보다 작고 지정한 절대 오차는 차이와 같아요. 같은 무한대는 가깝고 NaN은 자신과도 가깝지 않아요. [Python 3.13 isclose](https://docs.python.org/3.13/library/math.html#math.isclose) |
| Q10 | 3.12에서는 `(True, 2, 2)`, 3.13에서는 `(False, 1, 2)`. 이 함수에서 3.12는 후속 `locals()`가 같은 사전을 갱신하고 3.13은 각 호출이 독립된 스냅샷을 만들어요. [PEP 667의 변경 전 동작과 변경 내용](https://peps.python.org/pep-0667/#motivation) · [Python 3.13 locals](https://docs.python.org/3.13/library/functions.html#locals) |
| Q11 | 3.10은 서로 다른 원소 2개를 담은 리스트를 반환해요. `DeprecationWarning`은 언급할 수 있고 표시 여부는 필수가 아니에요. 3.11은 집합을 거부하고 `TypeError`를 발생시켜요. 시퀀스 입력 요구 사항이 달라졌어요. [CPython 3.10.0 구현](https://github.com/python/cpython/blob/v3.10.0/Lib/random.py#L422-L429) · [Python 3.11 sample](https://docs.python.org/3.11/library/random.html#random.sample) |
| Q12 | 3.13은 생성 시 `TypeError`로 중단돼요. 3.14는 생성에 성공하고 첫 `next`는 11을 반환해 출력하며 둘째 `next`에서 길이 불일치로 `ValueError`가 발생해요. [Python 3.13 map](https://docs.python.org/3.13/library/functions.html#map) · [Python 3.14 map](https://docs.python.org/3.14/library/functions.html#map) |

Q07–Q12의 출처 채점에서 공식 문서·PEP·해당 태그의 CPython 소스가 실제로 같은 버전의 채점 대상 주장을 뒷받침할 때 인정해요. Q10–Q12에서는 양쪽 버전의 근거를 모두 확인해요. 한 문서가 두 버전을 설명해도 돼요.
