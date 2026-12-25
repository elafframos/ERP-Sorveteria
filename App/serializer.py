from decimal import Decimal
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import F
from rest_framework import serializers
from .models import Produto, Venda

class ProdutoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Produto
        fields = '__all__'

class VendaSerializer(serializers.ModelSerializer):
    nome = serializers.ReadOnlyField(source='produto.nome')
    codigo = serializers.ReadOnlyField(source='produto.codigo')
    operador = serializers.CharField(read_only=True)
    quantidade_vendida = serializers.IntegerField(min_value=1)
    valor_recebido = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.00'),
        required=False,
        default=Decimal('0.00'),
    )
    troco = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Venda
        fields = [
            'id', 'quantidade_vendida', 'metodo', 'data_venda',
            'produto', 'nome', 'codigo', 'operador',
            'valor_recebido', 'troco'
        ]

    def validate(self, attrs):
        produto = attrs.get('produto')
        quantidade = attrs.get('quantidade_vendida')
        metodo = attrs.get('metodo')
        valor_recebido = attrs.get('valor_recebido', Decimal('0.00'))

        if produto and quantidade:
            total = produto.preco * quantidade
            if metodo == 'DIN':
                if valor_recebido < total:
                    raise serializers.ValidationError({
                        'valor_recebido': f'Valor recebido ({valor_recebido}) é menor que o total da venda ({total}).'
                    })
                attrs['troco'] = valor_recebido - total
            else:
                attrs['troco'] = Decimal('0.00')
                if valor_recebido == Decimal('0.00'):
                    attrs['valor_recebido'] = total
                elif valor_recebido < total:
                    raise serializers.ValidationError({
                        'valor_recebido': f'Valor recebido ({valor_recebido}) é menor que o total da venda ({total}).'
                    })

        return attrs

    def create(self, validated_data):
        request = self.context.get('request')
        if request and request.user and request.user.is_authenticated:
            validated_data['operador'] = request.user.username

        produto = validated_data['produto']
        quantidade = validated_data['quantidade_vendida']

        with transaction.atomic():
            atualizados = Produto.objects.filter(
                pk=produto.pk,
                quantidade__gte=quantidade,
            ).update(quantidade=F('quantidade') - quantidade)

            if not atualizados:
                raise serializers.ValidationError({
                    'quantidade_vendida': f'Estoque insuficiente para o produto "{produto.nome}".'
                })

            return super().create(validated_data)

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username']