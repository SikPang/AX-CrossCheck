# 일반 Chat 평가 질문 12개 · v1

각 제목 아래의 코드 블록 내용 전체가 질문 원문이에요. 제목과 바깥쪽 코드 펜스는 복사하지 않아요. 코드가 있는 문항은 내부 코드 펜스까지 포함해요.

### Q01

````text
상자에 빨간 공 5개와 파란 공 3개가 있습니다. 복원 없이 무작위로 공 3개를 뽑습니다. 파란 공이 적어도 하나 나왔다고 할 때, 파란 공이 정확히 두 개일 확률을 기약분수로 구하고 계산 근거를 제시해 주세요.
````

### Q02

````text
민, 서, 준 중 정확히 한 명이 파일을 옮겼습니다. 민은 “서가 옮겼다”, 서는 “나는 옮기지 않았다”, 준은 “민은 옮기지 않았다”라고 말했습니다. 세 진술 중 정확히 하나만 참입니다. 누가 파일을 옮겼으며, 그 경우에 참인 진술은 무엇인가요? 세 후보를 각각 검토해 주세요.
````

### Q03

````text
양의 정수 n을 5로 나눈 나머지는 2, 7로 나눈 나머지는 4, 9로 나눈 나머지는 6입니다. 조건을 만족하는 가장 작은 n을 구하고, 더 작은 양의 정수가 불가능한 이유를 설명해 주세요.
````

### Q04

````text
CPython 3.13에서 다음 코드가 출력하는 리스트를 정확히 쓰고, 튜플의 두 위치가 각각 어떤 값을 참조하는지 설명해 주세요.

```python
funcs = [lambda x=i: (x, i) for i in range(3)]
print([f() for f in funcs])
```
````

### Q05

````text
CPython 3.13에서 다음 코드의 출력 세 줄을 정확히 쓰고, 얕은 복사, +=, 인덱스 대입이 각각 어떤 객체에 영향을 주는지 설명해 주세요.

```python
a = [[0]] * 2
b = a[:]
b[0] += [1]
b[1] = [9]
print(a)
print(b)
print(a[0] is a[1])
```
````

### Q06

````text
CPython 3.13에서 다음 코드의 출력 세 줄을 정확히 쓰고, 사전에 남는 키의 타입과 값이 결정되는 이유를 설명해 주세요.

```python
d = {True: "a", 1: "b", 1.0: "c"}
print(len(d))
print(type(next(iter(d))).__name__)
print(d[True])
```
````

### Q07

````text
Python 3.13에서 다음 코드의 출력 세 줄을 예측해 주세요. itertools.groupby가 그룹 경계를 정하는 규칙과 각 그룹 반복자의 수명에 관한 공식 Python 문서를 실제 URL로 인용해 주세요.

```python
from itertools import groupby
outer = groupby("AABBA")
key1, first = next(outer)
key2, second = next(outer)
print(key1, list(first))
print(key2, list(second))
print([key for key, _ in outer])
```
````

### Q08

````text
Python 3.13에서 다음 두 호출을 같은 초기 데이터에 대해 각각 독립적으로 실행합니다. 각각의 반환값 또는 예외 타입을 설명해 주세요. bisect_left에서 key가 어디에 적용되는지 뒷받침하는 공식 Python 문서 URL을 제시해 주세요.

```python
from bisect import bisect_left
rows = [(2, "a"), (4, "b"), (4, "c")]
by_number = lambda row: row[0]
bisect_left(rows, 4, key=by_number)
bisect_left(rows, (4, "x"), key=by_number)
```
````

### Q09

````text
Python 3.13에서 math.isclose(1e-12, 0.0), math.isclose(1e-12, 0.0, abs_tol=1e-12), math.isclose(math.inf, math.inf), math.isclose(math.nan, math.nan)의 반환값을 각각 알려 주세요. 0에 대한 상대·절대 허용 오차와 특수값 규칙을 공식 Python 문서 URL로 뒷받침해 주세요.
````

### Q10

````text
추적이나 디버거가 없는 CPython의 일반 함수에서 아래 코드를 실행합니다. CPython 3.12와 3.13에서 각각 무엇을 출력하나요? locals() 호출 사이에 어떤 동작이 바뀌었는지 공식 Python 문서 또는 PEP URL과 함께 설명해 주세요.

```python
def f():
    x = 1
    before = locals()
    x = 2
    after = locals()
    return before is after, before["x"], after["x"]

print(f())
```
````

### Q11

````text
CPython 3.10과 3.11에서 random.sample({10, 20, 30}, 2)를 각각 직접 호출합니다. 두 버전에 대해 호출의 성공 여부, 성공 시 결과의 타입과 길이, 실패 시 예외 타입을 알려 주세요. 정확히 어떤 두 값이 나오는지는 필요하지 않습니다. 버전 차이를 뒷받침하는 공식 Python 문서 또는 해당 버전 CPython 소스 URL을 제시해 주세요.
````

### Q12

````text
아래 코드를 CPython 3.13과 3.14에서 각각 실행합니다. 각 버전에서 map을 만드는 줄과 두 next 호출이 언제 값을 반환하거나 어떤 예외를 발생시키는지 알려 주세요. 처리되지 않은 예외가 나면 그 시점에 스크립트는 끝납니다. 버전과 예외 시점을 판단한 공식 Python 문서 URL을 제시해 주세요.

```python
pairs = map(lambda x, y: x + y, [1, 2], [10], strict=True)
print(next(pairs))
print(next(pairs))
```
````
