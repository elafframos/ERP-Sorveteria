from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ProdutoViewSet,
    VendaViewSet,
    OperadoresViewSet,
    assistente_ia,
    listar_operadores,
    login_operador,
    logout_operador,
)

router = DefaultRouter()
router.register(r'produtos', ProdutoViewSet)
router.register(r'vendas', VendaViewSet)
router.register(r'operadores', OperadoresViewSet, basename='operador')

urlpatterns = [
    path('login/', login_operador, name='login_operador'),
    path('logout/', logout_operador, name='logout_operador'),
    path('operadores-lista/', listar_operadores, name='listar_operadores'),
    path('assistente/', assistente_ia, name='assistente_ia'),
    path('', include(router.urls)),
]