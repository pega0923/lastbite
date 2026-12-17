"""LastBite 도메인 예외 정의."""


class LastBiteError(Exception):
    """LastBite 비즈니스 로직 기본 예외."""


class PermissionDeniedError(LastBiteError):
    """역할 또는 매장 소유권 권한 부족."""


class SuspendedUserError(LastBiteError):
    """누적 노쇼(3회 이상)로 이용 정지된 계정."""


class OutOfStockError(LastBiteError):
    """역경매 매진 또는 잔여 수량 부족."""


class PriceChangedError(LastBiteError):
    """낙찰 시점에 역경매 현재가가 변동되어 예상 단가와 불일치."""


class ConcurrencyConflictError(LastBiteError):
    """동시 트랜잭션 충돌 (직렬화 실패 등)."""


class InvalidPickupCodeError(LastBiteError):
    """존재하지 않거나 만료/기사용/타매장 픽업 코드."""


class InvalidOrderStateError(LastBiteError):
    """허용되지 않는 주문 상태 전이."""


class SimulatedFailureError(LastBiteError):
    """트랜잭션 롤백 검증을 위한 강제 오류."""
