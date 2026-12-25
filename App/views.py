from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.db import transaction
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import permissions, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from .assistente import responder_pergunta_ia
from .models import Produto, Venda
from .serializer import ProdutoSerializer, UserSerializer, VendaSerializer

MAX_BATCH_SIZE = 100


class IsAdminOrReadOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return bool(request.user and request.user.is_staff)


class IsAuthenticatedCreateReadOrAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in (*permissions.SAFE_METHODS, 'POST'):
            return True
        return bool(request.user.is_staff)


class ProdutoViewSet(viewsets.ModelViewSet):
    queryset = Produto.objects.all()
    serializer_class = ProdutoSerializer
    permission_classes = [IsAdminOrReadOnly]

    def create(self, request, *args, **kwargs):
        is_many = isinstance(request.data, list)
        if is_many and len(request.data) > MAX_BATCH_SIZE:
            return Response(
                {"erro": f"Limite máximo de {MAX_BATCH_SIZE} itens por requisição excedido."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = self.get_serializer(data=request.data, many=is_many)
        if serializer.is_valid():
            with transaction.atomic():
                serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class VendaViewSet(viewsets.ModelViewSet):
    queryset = Venda.objects.select_related('produto').order_by('-data_venda')
    serializer_class = VendaSerializer
    permission_classes = [IsAuthenticatedCreateReadOrAdmin]

    def create(self, request, *args, **kwargs):
        is_many = isinstance(request.data, list)
        if is_many and len(request.data) > MAX_BATCH_SIZE:
            return Response(
                {"erro": f"Limite máximo de {MAX_BATCH_SIZE} itens por requisição excedido."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = self.get_serializer(data=request.data, many=is_many)
        if serializer.is_valid():
            with transaction.atomic():
                serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class OperadoresViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def listar_operadores(request):
    usuarios = User.objects.all().values('id', 'username')
    return Response(usuarios)


@api_view(['POST'])
@ensure_csrf_cookie
@permission_classes([permissions.AllowAny])
@throttle_classes([ScopedRateThrottle])
def login_operador(request):
    username = request.data.get('username')
    password = request.data.get('password')

    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        return Response(
            {"erro": "Usuário e senha são obrigatórios."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = authenticate(username=username, password=password)

    if user is not None:
        login(request, user)
        request.session.modified = True
        return Response(
            {
                "mensagem": "Login realizado!",
                "id": user.id,
                "username": user.username,
                "is_staff": user.is_staff,
            },
            status=status.HTTP_200_OK,
        )
    return Response(
        {"erro": "Senha incorreta ou usuário inválido"},
        status=status.HTTP_401_UNAUTHORIZED,
    )


login_operador.throttle_scope = 'login'


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def logout_operador(request):
    Token.objects.filter(user=request.user).delete()
    logout(request)
    return Response({"mensagem": "Logout realizado com sucesso!"}, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([ScopedRateThrottle])
def assistente_ia(request):
    pergunta = request.data.get('pergunta')
    if not isinstance(pergunta, str) or not pergunta.strip():
        return Response(
            {"erro": "Envie uma pergunta válida."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if len(pergunta) > 500:
        return Response(
            {"erro": "A pergunta deve ter no máximo 500 caracteres."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    resultado = responder_pergunta_ia(pergunta.strip())
    return Response(resultado, status=status.HTTP_200_OK)


assistente_ia.throttle_scope = 'ia'