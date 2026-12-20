from rest_framework.views import APIView

from .authentication import ApexJWTAuthentication
from .permissions import IsApexAuthenticated


class ApexAPIView(APIView):
    """Apex console endpoints: staff JWT only, never pharmacy tenant tokens."""

    authentication_classes = [ApexJWTAuthentication]
    permission_classes = [IsApexAuthenticated]
