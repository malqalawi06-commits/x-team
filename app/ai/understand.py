from ..models import ScheduleRequest


def understand_request(text: str) -> ScheduleRequest:
    """Turn Arabic or English text into conditions and preferences.

    Use client.ask(..., ScheduleRequest). "If you can" means a preference.
    """
    raise NotImplementedError("understand_request")
