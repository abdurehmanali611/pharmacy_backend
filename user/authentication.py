from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken


class TenantJWTAuthentication(JWTAuthentication):
    """Pharmacy staff tokens only. Apex tokens share SECRET_KEY after the backend merge."""

    def get_validated_token(self, raw_token):
        validated = super().get_validated_token(raw_token)
        if validated.get("actor_type") == "apex":
            raise InvalidToken("Apex tokens cannot access pharmacy tenant APIs.")
        return validated
