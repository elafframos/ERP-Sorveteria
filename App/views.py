from rest_framework import viewsets, status, permissions
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from .models import Produto, Venda
from .serializer import ProdutoSerializer, VendaSerializer, UserSerializer
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_exempt
from rest_framework import permissions

class IsAdminOrReadOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return request.user and request.user.is_authenticated
        return request.user and request.user.is_staff

class ProdutoViewSet(viewsets.ModelViewSet):
    queryset = Produto.objects.all()
    serializer_class = ProdutoSerializer
    permission_classes = [IsAdminOrReadOnly]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, many=isinstance(request.data, list)) 
        if serializer.is_valid(): # Se o serialier for valido
            serializer.save() # Salvar
            return Response(serializer.data, status=status.HTTP_201_CREATED) # Caso se der certo
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST) # Caso se der erro 

class VendaViewSet(viewsets.ModelViewSet):
    queryset = Venda.objects.select_related('produto').order_by('-data_venda')
    serializer_class = VendaSerializer
    permission_classes = [permissions.IsAuthenticated]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(
            data=request.data,
            many=isinstance(request.data, list),
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class OperadoresViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = User.objects.all()
    serializer_class = UserSerializer 
    permission_classes = [permissions.AllowAny]

@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def listar_operadores(request):
    usuarios = User.objects.all().values('id', 'username')
    return Response(usuarios)

@api_view(['POST'])
@ensure_csrf_cookie
@permission_classes([permissions.AllowAny])
def login_operador(request):
    username = request.data.get('username')
    password = request.data.get('password')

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
    
@api_view(['POST'])
def logout_operador(request):
    logout(request) # Remove a sessão do banco de dados e limpa o cookie
    return Response({"mensagem": "Logout realizado com sucesso!"}, status=status.HTTP_200_OK)