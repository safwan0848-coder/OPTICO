from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .branch_access import stock_queryset_for
from .models import Branch
from .serializers import (
    BranchSerializer,
    OpticoTokenObtainPairSerializer,
    StockSerializer,
    UserSerializer,
)


class LoginView(TokenObtainPairView):
    serializer_class = OpticoTokenObtainPairSerializer
    permission_classes = [AllowAny]


class RefreshView(TokenRefreshView):
    permission_classes = [AllowAny]


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class BranchListView(generics.ListAPIView):
    serializer_class = BranchSerializer

    def get_queryset(self):
        user = self.request.user
        queryset = Branch.objects.filter(is_active=True)
        if not user.can_view_all_branches:
            if not user.branch_id:
                raise PermissionDenied("Your account has no branch assignment.")
            queryset = queryset.filter(pk=user.branch_id)
        return queryset


class StockListView(generics.ListAPIView):
    serializer_class = StockSerializer

    def get_queryset(self):
        return stock_queryset_for(
            self.request.user, self.request.query_params.get("branch")
        )


class StockDetailView(generics.RetrieveAPIView):
    serializer_class = StockSerializer

    def get_queryset(self):
        # Detail access is always checked against the user's own branch;
        # a direct request for another branch's stock returns 404.
        return stock_queryset_for(self.request.user)
