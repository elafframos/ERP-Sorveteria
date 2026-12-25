from decimal import Decimal
import json
import os
import unicodedata
import urllib.error
import urllib.request

from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone

from .models import Produto, Venda


def _normalizar_texto(texto: str) -> str:
    sem_acento = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode('ascii')
    return sem_acento.lower().strip()


def _fmt_moeda(valor) -> str:
    num = Decimal(valor or 0)
    return f"R$ {num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def coletar_resumo_negocio() -> dict:
    produtos = list(Produto.objects.all().order_by('nome').values('id', 'nome', 'codigo', 'quantidade', 'preco'))
    estoque_baixo = [p for p in produtos if p['quantidade'] <= 10]
    sem_estoque = [p for p in produtos if p['quantidade'] == 0]

    valor_expr = ExpressionWrapper(
        F('quantidade_vendida') * F('produto__preco'),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )

    hoje = timezone.localdate()
    agg_geral = Venda.objects.aggregate(
        total_itens=Sum('quantidade_vendida'),
        faturamento=Sum(valor_expr),
    )
    agg_hoje = Venda.objects.filter(data_venda__date=hoje).aggregate(
        total_itens=Sum('quantidade_vendida'),
        faturamento=Sum(valor_expr),
    )

    top_produtos = list(
        Venda.objects.values('produto__nome')
        .annotate(qtd=Sum('quantidade_vendida'), total=Sum(valor_expr))
        .order_by('-qtd')[:5]
    )

    por_metodo = list(
        Venda.objects.values('metodo')
        .annotate(qtd=Sum('quantidade_vendida'), total=Sum(valor_expr))
        .order_by('-total')
    )

    return {
        'total_produtos': len(produtos),
        'produtos': produtos,
        'estoque_baixo': estoque_baixo,
        'sem_estoque': sem_estoque,
        'total_itens_vendidos': agg_geral['total_itens'] or 0,
        'faturamento_total': agg_geral['faturamento'] or Decimal('0.00'),
        'itens_hoje': agg_hoje['total_itens'] or 0,
        'faturamento_hoje': agg_hoje['faturamento'] or Decimal('0.00'),
        'top_produtos': top_produtos,
        'por_metodo': por_metodo,
    }


def _formatar_contexto_llm(dados: dict) -> str:
    linhas = [
        f"Total de produtos cadastrados: {dados['total_produtos']}",
        f"Vendas hoje: {dados['itens_hoje']} unidades, faturamento {_fmt_moeda(dados['faturamento_hoje'])}",
        f"Vendas totais: {dados['total_itens_vendidos']} unidades, faturamento {_fmt_moeda(dados['faturamento_total'])}",
        "Top produtos mais vendidos:",
    ]
    for item in dados['top_produtos']:
        linhas.append(f"- {item['produto__nome']}: {item['qtd']} un ({_fmt_moeda(item['total'])})")

    linhas.append("Faturamento por método:")
    for m in dados['por_metodo']:
        linhas.append(f"- {m['metodo']}: {m['qtd']} un ({_fmt_moeda(m['total'])})")

    linhas.append("Produtos e estoque atual (até 50):")
    for p in dados['produtos'][:50]:
        linhas.append(f"- {p['nome']} (cód {p['codigo']}): {p['quantidade']} un, preço {_fmt_moeda(p['preco'])}")

    return "\n".join(linhas)


def _consultar_llm_externo(pergunta: str, contexto: str):
    prompt_sistema = (
        "Você é um assistente de gestão de uma sorveteria (SorveSystem ERP). "
        "Responda em português de forma clara, objetiva e amigável usando apenas os dados fornecidos. "
        "Se um dado não existir no resumo, informe isso claramente sem inventar números."
    )

    gemini_key = os.getenv('GEMINI_API_KEY')
    if gemini_key:
        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
        payload = json.dumps({
            "systemInstruction": {"parts": [{"text": prompt_sistema}]},
            "contents": [{
                "parts": [{"text": f"Dados atuais do sistema:\n{contexto}\n\nPergunta: {pergunta}"}]
            }],
        }).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                'Content-Type': 'application/json',
                'x-goog-api-key': gemini_key,
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode('utf-8'))
                texto = body['candidates'][0]['content']['parts'][0]['text']
                return texto.strip(), 'gemini'
        except (urllib.error.URLError, KeyError, IndexError, TimeoutError, ValueError):
            pass

    openai_key = os.getenv('OPENAI_API_KEY')
    if openai_key:
        url = "https://api.openai.com/v1/chat/completions"
        payload = json.dumps({
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": prompt_sistema},
                {"role": "user", "content": f"Dados atuais do sistema:\n{contexto}\n\nPergunta: {pergunta}"},
            ],
            "temperature": 0.2,
        }).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {openai_key}',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode('utf-8'))
                texto = body['choices'][0]['message']['content']
                return texto.strip(), 'openai'
        except (urllib.error.URLError, KeyError, IndexError, TimeoutError, ValueError):
            pass

    return None


def _responder_local(pergunta: str, dados: dict) -> str:
    q = _normalizar_texto(pergunta)

    # 1. Busca por produto específico (nome ou código)
    encontrados = [
        p for p in dados['produtos']
        if _normalizar_texto(p['nome']) in q or _normalizar_texto(str(p['codigo'])) in q
    ]
    if encontrados:
        linhas = ["Encontrei os seguintes produtos relacionados à sua pergunta:"]
        for p in encontrados[:5]:
            linhas.append(
                f"• {p['nome']} (cód. {p['codigo']}): {p['quantidade']} un em estoque | Preço: {_fmt_moeda(p['preco'])}"
            )
        return "\n".join(linhas)

    # 2. Estoque baixo / zerado
    if any(k in q for k in ('acabando', 'baixo', 'falta', 'zerado', 'repor', 'reposicao')):
        if not dados['estoque_baixo']:
            return "Nenhum produto está com estoque baixo no momento (todos têm mais de 10 unidades)."
        linhas = ["Produtos com estoque baixo (até 10 unidades):"]
        for p in dados['estoque_baixo'][:10]:
            status = "ESGOTADO" if p['quantidade'] == 0 else f"{p['quantidade']} un"
            linhas.append(f"• {p['nome']} (cód. {p['codigo']}): {status}")
        return "\n".join(linhas)

    # 3. Mais vendidos / ranking
    if any(k in q for k in ('mais vendido', 'mais vendidos', 'top', 'campeao', 'ranking', 'popular')):
        if not dados['top_produtos']:
            return "Ainda não há vendas registradas para montar o ranking."
        linhas = ["Top produtos mais vendidos:"]
        for idx, item in enumerate(dados['top_produtos'], start=1):
            linhas.append(f"{idx}. {item['produto__nome']} — {item['qtd']} un ({_fmt_moeda(item['total'])})")
        return "\n".join(linhas)

    # 4. Formas de pagamento
    if any(k in q for k in ('pagamento', 'metodo', 'pix', 'dinheiro', 'debito', 'credito', 'cartao')):
        if not dados['por_metodo']:
            return "Ainda não há vendas registradas por forma de pagamento."
        nomes_metodo = {'PIX': 'Pix', 'DIN': 'Dinheiro', 'DEB': 'Débito', 'CRE': 'Crédito'}
        linhas = ["Vendas por forma de pagamento:"]
        for m in dados['por_metodo']:
            nome = nomes_metodo.get(m['metodo'], m['metodo'])
            linhas.append(f"• {nome}: {m['qtd']} un — {_fmt_moeda(m['total'])}")
        return "\n".join(linhas)

    # 5. Vendas de hoje
    if 'hoje' in q:
        return (
            f"Hoje foram vendidos {dados['itens_hoje']} picolés, "
            f"com faturamento de {_fmt_moeda(dados['faturamento_hoje'])}."
        )

    # 6. Faturamento / vendas gerais
    if any(k in q for k in ('venda', 'vendas', 'faturamento', 'receita', 'faturou', 'total', 'quanto')):
        lider = dados['top_produtos'][0]['produto__nome'] if dados['top_produtos'] else 'N/A'
        return (
            f"Resumo de vendas:\n"
            f"• Hoje: {dados['itens_hoje']} un — {_fmt_moeda(dados['faturamento_hoje'])}\n"
            f"• Total acumulado: {dados['total_itens_vendidos']} un — {_fmt_moeda(dados['faturamento_total'])}\n"
            f"• Produto mais vendido: {lider}"
        )

    # 7. Estoque / produtos gerais
    if any(k in q for k in ('produto', 'produtos', 'estoque', 'catalogo', 'preco', 'sabores', 'sabor')):
        if not dados['produtos']:
            return "Não há produtos cadastrados no momento."
        total_un = sum(p['quantidade'] for p in dados['produtos'])
        linhas = [
            f"Há {dados['total_produtos']} produtos cadastrados ({total_un} unidades totais em estoque).",
            f"Produtos com estoque baixo (<= 10 un): {len(dados['estoque_baixo'])}.",
        ]
        for p in dados['produtos'][:8]:
            linhas.append(f"• {p['nome']}: {p['quantidade']} un ({_fmt_moeda(p['preco'])})")
        if len(dados['produtos']) > 8:
            linhas.append(f"... e mais {len(dados['produtos']) - 8} produtos.")
        return "\n".join(linhas)

    # 8. Resumo padrão
    return (
        f"Resumo atual do SorveSystem:\n"
        f"• Produtos cadastrados: {dados['total_produtos']} ({len(dados['estoque_baixo'])} com estoque baixo)\n"
        f"• Vendas hoje: {dados['itens_hoje']} un ({_fmt_moeda(dados['faturamento_hoje'])})\n"
        f"• Faturamento total: {_fmt_moeda(dados['faturamento_total'])}\n\n"
        "Você pode perguntar sobre estoque baixo, produto mais vendido, vendas de hoje, formas de pagamento ou um sabor específico."
    )


def responder_pergunta_ia(pergunta: str) -> dict:
    dados = coletar_resumo_negocio()
    contexto = _formatar_contexto_llm(dados)

    externo = _consultar_llm_externo(pergunta, contexto)
    if externo:
        resposta, motor = externo
        return {'resposta': resposta, 'motor': motor}

    return {'resposta': _responder_local(pergunta, dados), 'motor': 'local'}
