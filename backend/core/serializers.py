from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import Branch, BranchStock, Product, User


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ["id", "code", "name", "address", "phone", "is_active"]


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["id", "sku", "name", "category", "brand", "sell_price", "gst_rate"]


class UserSerializer(serializers.ModelSerializer):
    branch = BranchSerializer(read_only=True)
    role_label = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "role",
            "role_label",
            "branch",
            "is_staff",
            "is_superuser",
        ]

    def get_role_label(self, obj):
        return obj.get_role_display()


class StockSerializer(serializers.ModelSerializer):
    branch = BranchSerializer(read_only=True)
    product = ProductSerializer(read_only=True)

    class Meta:
        model = BranchStock
        fields = [
            "id",
            "branch",
            "product",
            "quantity_on_hand",
            "reorder_level",
            "updated_at",
        ]


class OpticoTokenObtainPairSerializer(TokenObtainPairSerializer):
    """JWT login that also returns the authenticated user's branch context."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["email"] = user.email
        token["role"] = user.role
        token["branch_id"] = str(user.branch_id) if user.branch_id else None
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = UserSerializer(self.user).data
        return data
