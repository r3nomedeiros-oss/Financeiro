from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional, List
import uuid
import time
from datetime import datetime, timedelta
from database import get_supabase, get_supabase_admin
from auth import hash_password, verify_password, create_access_token, decode_access_token
from models import (
    UserRegister, UserLogin, Token,
    ContaBancariaCreate, ContaBancariaUpdate,
    PlanoContasCreate, PlanoContasUpdate,
    MovimentacaoCreate, MovimentacaoUpdate,
    PlanejamentoCreate, PlanejamentoUpdate,
    ProjecaoUpdate, ReorderItem
)

app = FastAPI(title="Sistema Financeiro Industrial")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Dependência para pegar user_id do token
async def get_current_user(authorization: Optional[str] = Header(None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Token não fornecido")
    
    token = authorization.replace("Bearer ", "")
    payload = decode_access_token(token)
    
    if not payload:
        raise HTTPException(status_code=401, detail="Token inválido")
    
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Token inválido")
    
    return user_id


def _is_user_admin(user_row: dict) -> bool:
    """Lê o campo is_admin de forma resiliente (caso a coluna não exista ainda)."""
    return bool(user_row.get("is_admin")) if user_row else False


async def require_admin(user_id: str = Depends(get_current_user)) -> str:
    supabase = get_supabase()
    result = supabase.table("users").select("id, is_admin").eq("id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=401, detail="Usuário não encontrado")
    if not _is_user_admin(result.data[0]):
        raise HTTPException(status_code=403, detail="Acesso restrito a administradores")
    return user_id

# ============================================
# ROTAS DE AUTENTICAÇÃO
# ============================================

@app.post("/api/auth/register", response_model=Token)
async def register(user: UserRegister):
    supabase = get_supabase()
    
    # Verificar se email já existe
    result = supabase.table("users").select("*").eq("email", user.email).execute()
    if result.data:
        raise HTTPException(status_code=400, detail="Email já cadastrado")
    
    # Criar usuário
    user_id = str(uuid.uuid4())
    hashed_pwd = hash_password(user.password)
    
    new_user = {
        "id": user_id,
        "email": user.email,
        "password_hash": hashed_pwd,
        "nome": user.nome,
        "created_at": datetime.utcnow().isoformat()
    }
    
    supabase.table("users").insert(new_user).execute()
    
    # Criar token
    token = create_access_token({"sub": user_id, "email": user.email})
    
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user_id, "email": user.email, "nome": user.nome, "is_admin": False}
    }

@app.post("/api/auth/login", response_model=Token)
async def login(credentials: UserLogin):
    try:
        supabase = get_supabase()
        
        # Buscar usuário
        result = supabase.table("users").select("*").eq("email", credentials.email).execute()
        
        if not result.data:
            raise HTTPException(status_code=401, detail="Email ou senha incorretos")
        
        user = result.data[0]
        
        # Verificar senha
        if not verify_password(credentials.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Email ou senha incorretos")
        
        # Criar token
        token = create_access_token({"sub": user["id"], "email": user["email"]})
        
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {
                "id": user["id"],
                "email": user["email"],
                "nome": user["nome"],
                "is_admin": _is_user_admin(user),
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Erro no login: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erro interno: {str(e)}")

@app.get("/api/auth/me")
async def get_me(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    result = supabase.table("users").select("id, email, nome, is_admin").eq("id", user_id).execute()
    
    if not result.data:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    user = result.data[0]
    return {
        "id": user["id"],
        "email": user["email"],
        "nome": user["nome"],
        "is_admin": _is_user_admin(user),
    }

# ============================================
# ROTAS DE GESTÃO DE USUÁRIOS (ADMIN)
# ============================================

@app.get("/api/users")
async def list_users(admin_id: str = Depends(require_admin)):
    supabase = get_supabase()
    result = (
        supabase.table("users")
        .select("id, email, nome, is_admin, created_at")
        .order("created_at", desc=False)
        .execute()
    )
    return [
        {
            "id": u["id"],
            "email": u["email"],
            "nome": u["nome"],
            "is_admin": _is_user_admin(u),
            "created_at": u.get("created_at"),
        }
        for u in (result.data or [])
    ]


@app.delete("/api/users/{target_id}")
async def delete_user(target_id: str, admin_id: str = Depends(require_admin)):
    if target_id == admin_id:
        raise HTTPException(status_code=400, detail="Você não pode excluir sua própria conta")
    
    supabase = get_supabase()
    result = supabase.table("users").select("id, is_admin").eq("id", target_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    # Apaga dados associados antes (para não violar FK eventual)
    for tabela in [
        "movimentacoes",
        "planejamento",
        "plano_contas",
        "contas_bancarias",
        "projecoes_fluxo_caixa",
    ]:
        try:
            supabase.table(tabela).delete().eq("user_id", target_id).execute()
        except Exception as e:
            print(f"Aviso ao limpar {tabela} do user {target_id}: {e}")
    
    supabase.table("users").delete().eq("id", target_id).execute()
    return {"success": True, "deleted_id": target_id}


@app.patch("/api/users/{target_id}/admin")
async def set_user_admin(target_id: str, payload: dict, admin_id: str = Depends(require_admin)):
    is_admin = bool(payload.get("is_admin", False))
    if target_id == admin_id and not is_admin:
        raise HTTPException(status_code=400, detail="Você não pode remover seu próprio acesso de admin")
    
    supabase = get_supabase()
    result = supabase.table("users").select("id").eq("id", target_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    supabase.table("users").update({"is_admin": is_admin}).eq("id", target_id).execute()
    return {"success": True, "id": target_id, "is_admin": is_admin}


# ============================================
# ROTAS DE PROJEÇÃO DE FLUXO DE CAIXA
# ============================================

@app.get("/api/projecoes")
async def listar_projecoes(user_id: str = Depends(get_current_user)):
    """Retorna todas as projeções do usuário, substituindo o localStorage."""
    supabase = get_supabase_admin()
    result = (
        supabase.table("projecoes_fluxo_caixa")
        .select("chave, dados")
        .eq("user_id", user_id)
        .execute()
    )
    return {row["chave"]: row.get("dados") for row in (result.data or [])}


@app.put("/api/projecoes")
async def salvar_projecao(payload: ProjecaoUpdate, user_id: str = Depends(get_current_user)):
    """Salva uma projeção por chave, isolada pelo usuário autenticado."""
    chaves_validas = {
        "projecao_fluxo_caixa_v1",
        "projecao_contas_pagar_v1",
        "projecao_contas_receber_v1",
    }
    if payload.chave not in chaves_validas:
        raise HTTPException(status_code=400, detail="Chave de projeção inválida")

    supabase = get_supabase_admin()
    result = supabase.table("projecoes_fluxo_caixa").upsert(
        {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "chave": payload.chave,
            "dados": payload.dados,
            "updated_at": datetime.utcnow().isoformat(),
        },
        on_conflict="user_id,chave",
    ).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="Não foi possível salvar a projeção")
    return {"success": True, "chave": payload.chave}

# ============================================
# ROTAS DE CONTAS BANCÁRIAS
# ============================================

def _recalcular_saldo_conta(user_id: str, conta_id: str) -> None:
    """Recalcula o saldo_atual de uma conta de forma DETERMINÍSTICA:
    saldo_atual = saldo_inicial + soma(entradas) - soma(saídas).

    Usar após cada create/update/delete de movimentação garante que o saldo
    nunca "desande" por atualizações incrementais inconsistentes (ex.: troca de
    conta bancária na edição ou operações parciais)."""
    supabase = get_supabase()
    conta_res = supabase.table("contas_bancarias").select("*").eq("id", conta_id).eq("user_id", user_id).execute()
    if not conta_res.data:
        return
    saldo_inicial = float(conta_res.data[0].get("saldo_inicial") or 0)

    total = saldo_inicial
    # Paginar porque o Supabase trunca em 1000 registros por chamada
    PAGE_SIZE = 1000
    start = 0
    while True:
        movs = (
            supabase.table("movimentacoes")
            .select("tipo, valor")
            .eq("user_id", user_id)
            .eq("conta_bancaria_id", conta_id)
            .range(start, start + PAGE_SIZE - 1)
            .execute()
            .data or []
        )
        for m in movs:
            valor = float(m.get("valor") or 0)
            if m.get("tipo") == "entrada":
                total += valor
            else:
                total -= valor
        if len(movs) < PAGE_SIZE:
            break
        start += PAGE_SIZE

    supabase.table("contas_bancarias").update({"saldo_atual": total}).eq("id", conta_id).execute()


@app.post("/api/contas-bancarias/recalcular")
async def recalcular_saldos(user_id: str = Depends(get_current_user)):
    """Recalcula o saldo de TODAS as contas do usuário a partir das movimentações.
    Usado para corrigir saldos que ficaram inconsistentes."""
    supabase = get_supabase()
    contas = supabase.table("contas_bancarias").select("id").eq("user_id", user_id).execute().data or []
    for c in contas:
        _recalcular_saldo_conta(user_id, c["id"])
    result = supabase.table("contas_bancarias").select("*").eq("user_id", user_id).order("nome").execute()
    return result.data


@app.get("/api/contas-bancarias")
async def get_contas_bancarias(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    result = supabase.table("contas_bancarias").select("*").eq("user_id", user_id).order("nome").execute()
    return result.data

@app.post("/api/contas-bancarias")
async def create_conta_bancaria(conta: ContaBancariaCreate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    nova_conta = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "nome": conta.nome,
        "saldo_inicial": conta.saldo_inicial,
        "saldo_atual": conta.saldo_inicial,
        "created_at": datetime.utcnow().isoformat()
    }
    
    result = supabase.table("contas_bancarias").insert(nova_conta).execute()
    return result.data[0]

@app.put("/api/contas-bancarias/{conta_id}")
async def update_conta_bancaria(conta_id: str, conta: ContaBancariaUpdate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Verificar propriedade
    result = supabase.table("contas_bancarias").select("*").eq("id", conta_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Conta não encontrada")
    
    update_data = conta.dict(exclude_unset=True)
    result = supabase.table("contas_bancarias").update(update_data).eq("id", conta_id).execute()
    # Se o saldo inicial mudou, recalcula o saldo atual (inicial + entradas - saídas)
    if "saldo_inicial" in update_data:
        _recalcular_saldo_conta(user_id, conta_id)
        result = supabase.table("contas_bancarias").select("*").eq("id", conta_id).execute()
    return result.data[0]

@app.delete("/api/contas-bancarias/{conta_id}")
async def delete_conta_bancaria(conta_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Verificar propriedade
    result = supabase.table("contas_bancarias").select("*").eq("id", conta_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Conta não encontrada")
    
    supabase.table("contas_bancarias").delete().eq("id", conta_id).execute()
    return {"message": "Conta excluída com sucesso"}

# ============================================
# ROTAS DE PLANO DE CONTAS - HIERÁRQUICO
# ============================================

# Estrutura fixa de Categorias DRE (Nível 1 - Imutável)
CATEGORIAS_DRE = {
    "receita_bruta": {"nome": "(+) Receita Bruta", "tipo": "receita", "cor": "cyan"},
    "deducoes_vendas": {"nome": "(-) Deduções Sobre Vendas", "tipo": "despesa", "cor": "red"},
    "custos_variaveis": {"nome": "(-) Custos Variáveis", "tipo": "despesa", "cor": "red"},
    "custos_fixos": {"nome": "(-) Custos Fixos", "tipo": "despesa", "cor": "red"},
    "resultado_nao_operacional": {"nome": "Resultado Não Operacional", "tipo": "misto", "cor": "gray"},
    # Categoria especial: movimentações de transferência entre contas próprias.
    # NÃO entra em nenhum relatório (Dashboard / DRE / Planejamento).
    # Aparece apenas na tela de Movimentação Financeira e em seus filtros.
    "transferencias": {"nome": "Transferências entre Contas", "tipo": "misto", "cor": "indigo", "is_transferencia": True},
}


def _seed_transferencias_for_user(user_id: str) -> None:
    """Garante que existam os itens padrão de Transferências entre contas próprias
    para o usuário.

    Idempotente e *não-intrusivo*: só faz o seed se o usuário NÃO possuir
    NENHUM plano de contas na categoria 'transferencias'. Assim, se o usuário
    renomear/excluir itens, eles não são recriados.

    Cria dois itens (no nível 2 - subcategoria, sem filhos) dentro da
    categoria fixa 'transferencias':
      - 'Transferência entre contas próprias - efetuadas' (tipo: despesa)
      - 'Transferência entre contas próprias - recebidas' (tipo: receita)
    """
    supabase = get_supabase()
    existentes = supabase.table("plano_contas") \
        .select("id") \
        .eq("user_id", user_id) \
        .like("categoria", "transferencias|%") \
        .limit(1) \
        .execute().data or []
    if existentes:
        # Usuário já tem ao menos um item nessa categoria — não mexer
        return

    categoria_code = "transferencias|2|"
    defaults = [
        {"nome": "Transferência entre contas próprias - efetuadas", "tipo": "despesa"},
        {"nome": "Transferência entre contas próprias - recebidas", "tipo": "receita"},
    ]
    for d in defaults:
        supabase.table("plano_contas").insert({
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "nome": d["nome"],
            "tipo": d["tipo"],
            "categoria": categoria_code,
            "created_at": datetime.utcnow().isoformat()
        }).execute()


def _is_transferencia_mov(mov: dict) -> bool:
    """Identifica se a movimentação pertence à categoria de transferências
    entre contas próprias (não deve entrar em relatórios)."""
    plano_info = mov.get("plano_contas") or {}
    categoria_raw = (plano_info.get("categoria") or "") if isinstance(plano_info, dict) else ""
    return categoria_raw.split("|")[0] == "transferencias"


def _fetch_movimentacoes_periodo(user_id: str, data_inicio: Optional[str] = None,
                                 data_fim: Optional[str] = None,
                                 select: str = "*, plano_contas(*)") -> list:
    """Busca TODAS as movimentações do usuário em um período, paginando em blocos
    de 1000 para contornar o limite de linhas por chamada do Supabase.

    Sem isso, usuários com mais de 1000 movimentações no período teriam lançamentos
    silenciosamente descartados dos relatórios (Dashboard / DRE)."""
    supabase = get_supabase()
    PAGE_SIZE = 1000
    start = 0
    all_data: list = []
    while True:
        q = supabase.table("movimentacoes").select(select).eq("user_id", user_id)
        if data_inicio:
            q = q.gte("data", data_inicio)
        if data_fim:
            q = q.lt("data", data_fim)
        batch = q.range(start, start + PAGE_SIZE - 1).execute().data or []
        all_data.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
        start += PAGE_SIZE
    return all_data

@app.get("/api/categorias-dre")
async def get_categorias_dre():
    """Retorna as categorias fixas do DRE (Nível 1)"""
    return CATEGORIAS_DRE

@app.get("/api/plano-contas")
async def get_plano_contas(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    result = supabase.table("plano_contas").select("*").eq("user_id", user_id).order("categoria, nome").execute()
    return result.data

@app.get("/api/plano-contas/hierarquico")
async def get_plano_contas_hierarquico(user_id: str = Depends(get_current_user)):
    """Retorna plano de contas em estrutura de árvore hierárquica"""
    supabase = get_supabase()
    # Garante que os itens padrão de Transferências entre contas existam
    try:
        _seed_transferencias_for_user(user_id)
    except Exception as _e:
        # Não bloquear a listagem caso o seed falhe (logamos no stdout)
        print(f"[seed_transferencias] erro: {_e}")
    result = supabase.table("plano_contas").select("*").eq("user_id", user_id).order("categoria, nome").execute()
    planos = result.data
    
    # Construir árvore hierárquica
    # Formato da categoria: "{categoria_dre}|{nivel}|{parent_id}"
    # Nível 2: subcategoria (parent_id vazio)
    # Nível 3: item (parent_id = id da subcategoria)
    
    arvore = {}
    
    # Inicializar com categorias fixas
    for cat_id, cat_info in CATEGORIAS_DRE.items():
        arvore[cat_id] = {
            "id": cat_id,
            "nome": cat_info["nome"],
            "tipo": cat_info["tipo"],
            "cor": cat_info["cor"],
            "nivel": 1,
            "is_categoria_fixa": True,
            "subcategorias": []
        }
    
    # Separar subcategorias (nível 2) e itens (nível 3)
    subcategorias = {}
    itens = []
    
    for p in planos:
        categoria = p.get("categoria", "")
        if not categoria:
            continue
            
        partes = categoria.split("|")
        if len(partes) >= 2:
            cat_dre = partes[0]
            nivel = partes[1]
            parent_id = partes[2] if len(partes) > 2 else ""
            
            if nivel == "2":
                # Subcategoria
                ordem = int(partes[3]) if len(partes) > 3 and partes[3].isdigit() else 999
                subcategorias[p["id"]] = {
                    **p,
                    "categoria": cat_dre,
                    "nivel": 2,
                    "ordem": ordem,
                    "itens": []
                }
            elif nivel == "3":
                # Item
                ordem = int(partes[3]) if len(partes) > 3 and partes[3].isdigit() else 999
                itens.append({
                    **p,
                    "categoria": cat_dre,
                    "nivel": 3,
                    "parent_id": parent_id,
                    "ordem": ordem
                })
    
    # Adicionar itens às subcategorias
    for item in itens:
        parent_id = item.get("parent_id", "")
        if parent_id and parent_id in subcategorias:
            subcategorias[parent_id]["itens"].append(item)
    
    # Ordenar itens dentro de cada subcategoria
    for subcat_id in subcategorias:
        subcategorias[subcat_id]["itens"].sort(key=lambda x: x.get("ordem", 999))
    
    # Adicionar subcategorias às categorias do DRE
    for subcat_id, subcat in subcategorias.items():
        cat_dre = subcat["categoria"]
        if cat_dre in arvore:
            arvore[cat_dre]["subcategorias"].append(subcat)
    
    # Ordenar subcategorias dentro de cada categoria
    for cat_id in arvore:
        arvore[cat_id]["subcategorias"].sort(key=lambda x: x.get("ordem", 999))
    
    return arvore

@app.post("/api/plano-contas")
async def create_plano_contas(plano: PlanoContasCreate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Construir categoria no formato: "{categoria_dre}|{nivel}|{parent_id}"
    nivel = plano.nivel if plano.nivel else 2
    parent_id = plano.parent_id if plano.parent_id else ""
    categoria_dre = plano.categoria if plano.categoria else ""
    
    categoria_code = f"{categoria_dre}|{nivel}|{parent_id}"
    
    novo_plano = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "nome": plano.nome,
        "tipo": plano.tipo,
        "categoria": categoria_code,
        "created_at": datetime.utcnow().isoformat()
    }
    
    result = supabase.table("plano_contas").insert(novo_plano).execute()
    return result.data[0]

@app.put("/api/plano-contas/{plano_id}")
async def update_plano_contas(plano_id: str, plano: PlanoContasUpdate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Verificar propriedade
    result = supabase.table("plano_contas").select("*").eq("id", plano_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Plano de contas não encontrado")
    
    update_data = plano.dict(exclude_unset=True)
    # Remover campos que não existem na tabela do Supabase
    update_data.pop("nivel", None)
    update_data.pop("parent_id", None)
    result = supabase.table("plano_contas").update(update_data).eq("id", plano_id).execute()
    return result.data[0]

@app.delete("/api/plano-contas/{plano_id}")
async def delete_plano_contas(plano_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Verificar propriedade
    result = supabase.table("plano_contas").select("*").eq("id", plano_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Plano de contas não encontrado")
    
    # Buscar filhos (itens vinculados a esta subcategoria)
    all_planos = supabase.table("plano_contas").select("id, nome, categoria").eq("user_id", user_id).execute()
    children_ids = []
    for p in all_planos.data:
        cat = p.get("categoria", "")
        if f"|{plano_id}" in cat:
            children_ids.append(p["id"])
    
    # Verificar se filhos ou o próprio item têm movimentações
    ids_to_check = children_ids + [plano_id]
    for check_id in ids_to_check:
        movs = supabase.table("movimentacoes").select("id").eq("plano_contas_id", check_id).limit(1).execute()
        if movs.data:
            raise HTTPException(status_code=400, detail="Não é possível excluir. Existem movimentações vinculadas. Exclua as movimentações primeiro.")
    
    # Excluir filhos primeiro (cascade)
    for child_id in children_ids:
        supabase.table("plano_contas").delete().eq("id", child_id).execute()
    
    # Excluir o item
    supabase.table("plano_contas").delete().eq("id", plano_id).execute()
    return {"message": "Excluído com sucesso"}

@app.post("/api/plano-contas/reorder")
async def reorder_plano_contas(items: List[ReorderItem], user_id: str = Depends(get_current_user)):
    """Atualiza a ordem das subcategorias/itens"""
    supabase = get_supabase()
    
    for item in items:
        result = supabase.table("plano_contas").select("categoria").eq("id", item.id).eq("user_id", user_id).execute()
        if result.data:
            categoria = result.data[0]["categoria"]
            partes = categoria.split("|")
            if len(partes) >= 3:
                nova_categoria = f"{partes[0]}|{partes[1]}|{partes[2]}|{item.ordem}"
            elif len(partes) >= 2:
                nova_categoria = f"{partes[0]}|{partes[1]}||{item.ordem}"
            else:
                continue
            supabase.table("plano_contas").update({"categoria": nova_categoria}).eq("id", item.id).execute()
    
    return {"message": "Ordem atualizada"}

# ============================================
# ROTAS DE MOVIMENTAÇÕES
# ============================================

@app.get("/api/movimentacoes")
async def get_movimentacoes(
    mes: Optional[int] = None,
    ano: Optional[int] = None,
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    page: Optional[int] = 1,
    limit: Optional[int] = 100000,
    user_id: str = Depends(get_current_user)
):
    supabase = get_supabase()
    
    def build_query():
        q = supabase.table("movimentacoes").select("*, plano_contas(*), contas_bancarias:conta_bancaria_id(*)").eq("user_id", user_id)
        if data_inicio and data_fim:
            q = q.gte("data", data_inicio).lte("data", data_fim)
        elif data_inicio:
            q = q.gte("data", data_inicio)
        elif data_fim:
            q = q.lte("data", data_fim)
        elif mes and ano:
            di = f"{ano}-{mes:02d}-01"
            df = f"{ano + 1}-01-01" if mes == 12 else f"{ano}-{mes + 1:02d}-01"
            q = q.gte("data", di).lt("data", df)
        elif ano:
            q = q.gte("data", f"{ano}-01-01").lt("data", f"{ano + 1}-01-01")
        return q.order("data", desc=True).order("ordem", desc=True).order("created_at", desc=True)
    
    # Paginar internamente porque o Supabase trunca em 1000 registros por chamada
    PAGE_SIZE = 1000
    offset_inicial = (page - 1) * limit
    all_data = []
    fetched = 0
    while fetched < limit:
        start = offset_inicial + fetched
        end = start + min(PAGE_SIZE, limit - fetched) - 1
        result = build_query().range(start, end).execute()
        batch = result.data or []
        all_data.extend(batch)
        fetched += len(batch)
        if len(batch) < PAGE_SIZE:
            break
    return all_data

@app.post("/api/movimentacoes")
async def create_movimentacao(mov: MovimentacaoCreate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Validar conta bancária
    conta_result = supabase.table("contas_bancarias").select("id").eq("id", mov.conta_bancaria_id).eq("user_id", user_id).execute()
    if not conta_result.data:
        raise HTTPException(status_code=404, detail="Conta bancária não encontrada")
    
    nova_mov = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "data": mov.data,
        "tipo": mov.tipo,
        "plano_contas_id": mov.plano_contas_id,
        "complemento": mov.complemento,
        "conta_bancaria_id": mov.conta_bancaria_id,
        "valor": mov.valor,
        "ordem": int(time.time() * 1_000_000),  # Novo registro sempre no topo
        "created_at": datetime.utcnow().isoformat()
    }
    
    result = supabase.table("movimentacoes").insert(nova_mov).execute()
    # Recalcula o saldo da conta de forma determinística
    _recalcular_saldo_conta(user_id, mov.conta_bancaria_id)
    return result.data[0]

@app.put("/api/movimentacoes/{mov_id}")
async def update_movimentacao(mov_id: str, mov: MovimentacaoUpdate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Buscar movimentação original
    result = supabase.table("movimentacoes").select("*").eq("id", mov_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Movimentação não encontrada")
    
    mov_original = result.data[0]
    
    update_data = mov.dict(exclude_unset=True)
    result = supabase.table("movimentacoes").update(update_data).eq("id", mov_id).execute()
    
    # Recalcula o saldo das contas afetadas (original e nova, caso tenha mudado)
    contas_afetadas = {mov_original["conta_bancaria_id"]}
    if mov.conta_bancaria_id:
        contas_afetadas.add(mov.conta_bancaria_id)
    for cid in contas_afetadas:
        _recalcular_saldo_conta(user_id, cid)
    
    return result.data[0]

@app.delete("/api/movimentacoes/{mov_id}")
async def delete_movimentacao(mov_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Buscar movimentação
    result = supabase.table("movimentacoes").select("*").eq("id", mov_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Movimentação não encontrada")
    
    mov = result.data[0]
    
    supabase.table("movimentacoes").delete().eq("id", mov_id).execute()
    # Recalcula o saldo da conta após a exclusão
    _recalcular_saldo_conta(user_id, mov["conta_bancaria_id"])
    return {"message": "Movimentação excluída com sucesso"}

@app.post("/api/movimentacoes/reorder")
async def reorder_movimentacoes(items: List[ReorderItem], user_id: str = Depends(get_current_user)):
    """Atualiza a ordem (posição) de movimentações arrastadas pelo usuário.
    Cada item deve conter {id, ordem}. Apenas movimentações do próprio usuário são afetadas."""
    supabase = get_supabase()
    for item in items:
        supabase.table("movimentacoes") \
            .update({"ordem": int(item.ordem)}) \
            .eq("id", item.id) \
            .eq("user_id", user_id) \
            .execute()
    return {"message": "Ordem atualizada", "count": len(items)}

# ============================================
# ROTAS DE DASHBOARD
# ============================================

@app.get("/api/dashboard/dados")
async def get_dashboard_dados(
    mes: Optional[int] = None,
    ano: Optional[int] = None,
    user_id: str = Depends(get_current_user)
):
    supabase = get_supabase()
    
    # Buscar movimentações com filtros (paginado para não truncar em 1000)
    if mes and ano:
        data_inicio = f"{ano}-{mes:02d}-01"
        if mes == 12:
            data_fim = f"{ano + 1}-01-01"
        else:
            data_fim = f"{ano}-{mes + 1:02d}-01"
    elif ano:
        data_inicio = f"{ano}-01-01"
        data_fim = f"{ano + 1}-01-01"
    else:
        data_inicio = None
        data_fim = None
    
    movimentacoes = _fetch_movimentacoes_periodo(user_id, data_inicio, data_fim)
    # Excluir movimentações de Transferência entre contas próprias dos relatórios
    movimentacoes = [m for m in movimentacoes if not _is_transferencia_mov(m)]
    
    # Calcular totais
    total_entradas = sum(m["valor"] for m in movimentacoes if m["tipo"] == "entrada")
    total_saidas = sum(m["valor"] for m in movimentacoes if m["tipo"] == "saida")
    
    # Agrupar por plano de contas
    entradas_por_plano = {}
    saidas_por_plano = {}
    
    for m in movimentacoes:
        plano_nome = m["plano_contas"]["nome"] if m.get("plano_contas") else "Sem categoria"
        
        if m["tipo"] == "entrada":
            entradas_por_plano[plano_nome] = entradas_por_plano.get(plano_nome, 0) + m["valor"]
        else:
            saidas_por_plano[plano_nome] = saidas_por_plano.get(plano_nome, 0) + m["valor"]
    
    # Buscar saldos das contas
    contas = supabase.table("contas_bancarias").select("*").eq("user_id", user_id).execute().data
    
    # ============================================
    # Cálculo dos indicadores usando MESMA LÓGICA do DRE
    # (categorias reais do plano de contas, não percentuais arbitrários)
    # ============================================
    receita_bruta = 0.0
    deducoes = 0.0
    custos_variaveis = 0.0
    custos_fixos = 0.0
    receitas_nao_op = 0.0
    gastos_nao_op = 0.0
    
    for mov in movimentacoes:
        valor = mov["valor"]
        plano_info = mov.get("plano_contas") or {}
        categoria_raw = plano_info.get("categoria", "") or ""
        cat_dre = categoria_raw.split("|")[0] if categoria_raw else ""
        
        if cat_dre == "receita_bruta":
            receita_bruta += valor
        elif cat_dre == "deducoes_vendas":
            deducoes += valor
        elif cat_dre == "custos_variaveis":
            custos_variaveis += valor
        elif cat_dre == "custos_fixos":
            custos_fixos += valor
        elif cat_dre == "resultado_nao_operacional":
            if mov["tipo"] == "entrada":
                receitas_nao_op += valor
            else:
                gastos_nao_op += valor
        else:
            # Fallback: sem categoria DRE -> entradas em receita bruta, saídas em custos variáveis
            if mov["tipo"] == "entrada":
                receita_bruta += valor
            else:
                custos_variaveis += valor
    
    receita_liquida = receita_bruta - deducoes
    margem_contribuicao = receita_liquida - custos_variaveis
    resultado_operacional = margem_contribuicao - custos_fixos
    resultado_nao_operacional = receitas_nao_op - gastos_nao_op
    lucro_liquido = resultado_operacional + resultado_nao_operacional
    
    # Card "Receita" mostra Receita Bruta (igual primeira linha do DRE)
    receita = receita_bruta
    # Percentuais calculados sobre Receita Líquida (padrão contábil)
    base_pct = receita_liquida if receita_liquida > 0 else (receita_bruta if receita_bruta > 0 else 0)
    
    margem_contribuicao_pct = (margem_contribuicao / base_pct * 100) if base_pct > 0 else 0
    lucro_operacional_pct = (resultado_operacional / base_pct * 100) if base_pct > 0 else 0
    lucro_liquido_pct = (lucro_liquido / base_pct * 100) if base_pct > 0 else 0
    
    return {
        "total_entradas": total_entradas,
        "total_saidas": total_saidas,
        "entradas_por_plano": entradas_por_plano,
        "saidas_por_plano": saidas_por_plano,
        "contas": contas,
        "indicadores": {
            "receita": receita,
            "margem_contribuicao": margem_contribuicao,
            "margem_contribuicao_pct": margem_contribuicao_pct,
            "lucro_operacional": resultado_operacional,
            "lucro_operacional_pct": lucro_operacional_pct,
            "lucro_liquido": lucro_liquido,
            "lucro_liquido_pct": lucro_liquido_pct
        }
    }

# ============================================
# ROTAS DE DRE
# ============================================

# Estrutura padrão do DRE baseada na imagem do Excel
DRE_ESTRUTURA = [
    {"codigo": "1", "nome": "Receita com Vendas", "grupo": "receita_bruta", "tipo": "receita"},
    {"codigo": "2", "nome": "Impostos Sobre Vendas", "grupo": "deducoes_vendas", "tipo": "despesa"},
    {"codigo": "3", "nome": "Outras Deduções", "grupo": "deducoes_vendas", "tipo": "despesa"},
    {"codigo": "4", "nome": "Custos com Fornecedores", "grupo": "custos_variaveis", "tipo": "despesa"},
    {"codigo": "21", "nome": "Custos com Vendas", "grupo": "custos_variaveis", "tipo": "despesa"},
    {"codigo": "22", "nome": "Custos com Produção", "grupo": "custos_variaveis", "tipo": "despesa"},
    {"codigo": "5", "nome": "Gastos com Pessoal", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "6", "nome": "Gastos com Ocupação", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "7", "nome": "Gastos com Serviços de Terceiros", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "16", "nome": "Gastos Operacionais", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "17", "nome": "Gastos Financeiros", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "18", "nome": "Gastos com Veículos", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "19", "nome": "Despesas com Materiais e Equipamentos", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "20", "nome": "Gastos Administrativos", "grupo": "custos_fixos", "tipo": "despesa"},
    {"codigo": "9", "nome": "Receitas não Operacionais", "grupo": "resultado_nao_operacional", "tipo": "receita"},
    {"codigo": "10", "nome": "Gastos não Operacionais", "grupo": "resultado_nao_operacional", "tipo": "despesa"},
    {"codigo": "12", "nome": "Investimentos", "grupo": "resultado_nao_operacional", "tipo": "despesa"},
]

@app.get("/api/dre/anual/{ano}")
async def get_dre_anual(ano: int, user_id: str = Depends(get_current_user)):
    """Retorna DRE anual completo no formato de planilha (Jan-Dez + Total)"""
    supabase = get_supabase()
    
    # Buscar todas as movimentações do ano (paginado para não truncar em 1000)
    data_inicio = f"{ano}-01-01"
    data_fim = f"{ano + 1}-01-01"
    
    movimentacoes = _fetch_movimentacoes_periodo(user_id, data_inicio, data_fim)
    # Excluir Transferências entre contas próprias do DRE anual
    movimentacoes = [m for m in movimentacoes if not _is_transferencia_mov(m)]
    
    # Buscar plano de contas do usuário
    planos = supabase.table("plano_contas").select("*").eq("user_id", user_id).execute().data
    
    # Criar mapeamento de plano_contas_id para grupo DRE
    plano_to_grupo = {}
    for plano in planos:
        categoria = plano.get("categoria", "")
        if categoria:
            plano_to_grupo[plano["id"]] = categoria
    
    # Inicializar estrutura de dados mensais
    meses = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", 
             "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
    
    # Estrutura para armazenar valores por grupo e mês
    dados_por_grupo = {}
    for item in DRE_ESTRUTURA:
        dados_por_grupo[item["codigo"]] = {
            "nome": item["nome"],
            "grupo": item["grupo"],
            "tipo": item["tipo"],
            "meses": {m: 0.0 for m in meses},
            "total": 0.0
        }
    
    # Processar movimentações - agora também por plano_contas_id individual
    valores_por_plano = {}  # {plano_id: {mes: valor}}
    
    for mov in movimentacoes:
        plano_id = mov.get("plano_contas_id")
        valor = mov["valor"]
        data = mov["data"]
        mes_idx = int(data.split("-")[1]) - 1
        mes_nome = meses[mes_idx]
        
        # Armazenar valor por plano_contas_id individual
        if plano_id:
            if plano_id not in valores_por_plano:
                valores_por_plano[plano_id] = {m: 0.0 for m in meses}
            valores_por_plano[plano_id][mes_nome] += valor
        
        # Mapear para categoria DRE baseado no formato da categoria do plano
        plano_info = mov.get("plano_contas", {})
        categoria_raw = plano_info.get("categoria", "") or ""
        
        cat_dre = ""
        if categoria_raw:
            partes = categoria_raw.split("|")
            cat_dre = partes[0] if partes and partes[0] else ""

        if cat_dre == "receita_bruta":
            dados_por_grupo["1"]["meses"][mes_nome] += valor
            dados_por_grupo["1"]["total"] += valor
        elif cat_dre == "deducoes_vendas":
            if "imposto" in (plano_info.get("nome") or "").lower():
                dados_por_grupo["2"]["meses"][mes_nome] += valor
                dados_por_grupo["2"]["total"] += valor
            else:
                dados_por_grupo["3"]["meses"][mes_nome] += valor
                dados_por_grupo["3"]["total"] += valor
        elif cat_dre == "custos_variaveis":
            dados_por_grupo["4"]["meses"][mes_nome] += valor
            dados_por_grupo["4"]["total"] += valor
        elif cat_dre == "custos_fixos":
            dados_por_grupo["5"]["meses"][mes_nome] += valor
            dados_por_grupo["5"]["total"] += valor
        elif cat_dre == "resultado_nao_operacional":
            if mov["tipo"] == "entrada":
                dados_por_grupo["9"]["meses"][mes_nome] += valor
                dados_por_grupo["9"]["total"] += valor
            else:
                dados_por_grupo["10"]["meses"][mes_nome] += valor
                dados_por_grupo["10"]["total"] += valor
        else:
            # Fallback se categoria DRE não reconhecida: entrada → receita_bruta, saída → custos_variaveis
            if mov["tipo"] == "entrada":
                dados_por_grupo["1"]["meses"][mes_nome] += valor
                dados_por_grupo["1"]["total"] += valor
            else:
                dados_por_grupo["4"]["meses"][mes_nome] += valor
                dados_por_grupo["4"]["total"] += valor
    
    # Calcular totais por grupo para cada mês
    def calcular_grupo(codigos, meses_dados):
        resultado = {m: 0.0 for m in meses}
        resultado["total"] = 0.0
        for codigo in codigos:
            for mes in meses:
                resultado[mes] += dados_por_grupo[codigo]["meses"][mes]
            resultado["total"] += dados_por_grupo[codigo]["total"]
        return resultado
    
    # Receita Bruta
    receita_bruta = calcular_grupo(["1"], meses)
    
    # Deduções
    deducoes = calcular_grupo(["2", "3"], meses)
    
    # Receita Líquida
    receita_liquida = {m: receita_bruta[m] - deducoes[m] for m in meses}
    receita_liquida["total"] = receita_bruta["total"] - deducoes["total"]
    
    # Custos Variáveis
    custos_variaveis = calcular_grupo(["4", "21", "22"], meses)
    
    # Margem de Contribuição
    margem_contribuicao = {m: receita_liquida[m] - custos_variaveis[m] for m in meses}
    margem_contribuicao["total"] = receita_liquida["total"] - custos_variaveis["total"]
    
    # % Margem de Contribuição
    margem_contribuicao_pct = {}
    for m in meses:
        margem_contribuicao_pct[m] = (margem_contribuicao[m] / receita_liquida[m] * 100) if receita_liquida[m] > 0 else 0
    margem_contribuicao_pct["total"] = (margem_contribuicao["total"] / receita_liquida["total"] * 100) if receita_liquida["total"] > 0 else 0
    
    # Custos Fixos
    custos_fixos = calcular_grupo(["5", "6", "7", "16", "17", "18", "19", "20"], meses)
    
    # Resultado Operacional
    resultado_operacional = {m: margem_contribuicao[m] - custos_fixos[m] for m in meses}
    resultado_operacional["total"] = margem_contribuicao["total"] - custos_fixos["total"]
    
    # Receitas não Operacionais
    receitas_nao_op = calcular_grupo(["9"], meses)
    
    # Gastos não Operacionais + Investimentos
    gastos_nao_op = calcular_grupo(["10", "12"], meses)
    
    # Resultado Não Operacional
    resultado_nao_operacional = {m: receitas_nao_op[m] - gastos_nao_op[m] for m in meses}
    resultado_nao_operacional["total"] = receitas_nao_op["total"] - gastos_nao_op["total"]
    
    # Lucro Líquido
    lucro_liquido = {m: resultado_operacional[m] + resultado_nao_operacional[m] for m in meses}
    lucro_liquido["total"] = resultado_operacional["total"] + resultado_nao_operacional["total"]
    
    # % Margem Líquida
    margem_liquida_pct = {}
    for m in meses:
        margem_liquida_pct[m] = (lucro_liquido[m] / receita_liquida[m] * 100) if receita_liquida[m] > 0 else 0
    margem_liquida_pct["total"] = (lucro_liquido["total"] / receita_liquida["total"] * 100) if receita_liquida["total"] > 0 else 0
    
    return {
        "ano": ano,
        "meses": meses,
        "linhas": dados_por_grupo,
        "valores_por_plano": valores_por_plano,  # Novo: valores individuais por plano_contas_id
        "totais": {
            "receita_bruta": receita_bruta,
            "deducoes_vendas": deducoes,
            "receita_liquida": receita_liquida,
            "custos_variaveis": custos_variaveis,
            "margem_contribuicao": margem_contribuicao,
            "margem_contribuicao_pct": margem_contribuicao_pct,
            "custos_fixos": custos_fixos,
            "resultado_operacional": resultado_operacional,
            "receitas_nao_operacionais": receitas_nao_op,
            "gastos_nao_operacionais": gastos_nao_op,
            "resultado_nao_operacional": resultado_nao_operacional,
            "lucro_liquido": lucro_liquido,
            "margem_liquida_pct": margem_liquida_pct
        }
    }

@app.get("/api/dre/{mes}/{ano}")
async def get_dre(mes: int, ano: int, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Buscar movimentações do mês
    data_inicio = f"{ano}-{mes:02d}-01"
    if mes == 12:
        data_fim = f"{ano + 1}-01-01"
    else:
        data_fim = f"{ano}-{mes + 1:02d}-01"
    
    movimentacoes = _fetch_movimentacoes_periodo(user_id, data_inicio, data_fim)
    # Excluir Transferências entre contas próprias do DRE mensal
    movimentacoes = [m for m in movimentacoes if not _is_transferencia_mov(m)]
    
    # Calcular DRE
    receitas = sum(m["valor"] for m in movimentacoes if m["tipo"] == "entrada")
    
    # Separar custos e despesas (simplificado)
    total_saidas = sum(m["valor"] for m in movimentacoes if m["tipo"] == "saida")
    custos = total_saidas * 0.4  # 40% são custos
    despesas_operacionais = total_saidas * 0.6  # 60% são despesas
    
    lucro_bruto = receitas - custos
    lucro_operacional = lucro_bruto - despesas_operacionais
    impostos = lucro_operacional * 0.15 if lucro_operacional > 0 else 0
    lucro_liquido = lucro_operacional - impostos
    
    return {
        "mes": mes,
        "ano": ano,
        "receitas": receitas,
        "custos": custos,
        "lucro_bruto": lucro_bruto,
        "despesas_operacionais": despesas_operacionais,
        "lucro_operacional": lucro_operacional,
        "impostos": impostos,
        "lucro_liquido": lucro_liquido,
        "margem_bruta_pct": (lucro_bruto / receitas * 100) if receitas > 0 else 0,
        "margem_operacional_pct": (lucro_operacional / receitas * 100) if receitas > 0 else 0,
        "margem_liquida_pct": (lucro_liquido / receitas * 100) if receitas > 0 else 0
    }

@app.post("/api/plano-contas/criar-padrao")
async def criar_plano_contas_padrao(user_id: str = Depends(get_current_user)):
    """Cria o plano de contas padrão para DRE com estrutura hierárquica"""
    supabase = get_supabase()
    
    planos_criados = []
    
    # Estrutura hierárquica padrão
    # categoria = "{categoria_dre}|{nivel}|{parent_id}"
    # Ex: "custos_fixos|2|" para subcategoria
    # Ex: "custos_fixos|3|{subcat_id}" para item
    
    estrutura_padrao = {
        "receita_bruta": [
            {"nome": "Receita com Vendas", "tipo": "receita", "itens": [
                "Vendas de Produtos", "Prestação de Serviços"
            ]}
        ],
        "deducoes_vendas": [
            {"nome": "Impostos Sobre Vendas", "tipo": "despesa", "itens": [
                "ICMS", "PIS/COFINS", "ISS"
            ]},
            {"nome": "Outras Deduções", "tipo": "despesa", "itens": [
                "Devoluções", "Descontos Concedidos"
            ]}
        ],
        "custos_variaveis": [
            {"nome": "Custos com Fornecedores", "tipo": "despesa", "itens": [
                "Matéria Prima", "Insumos"
            ]},
            {"nome": "Custos com Vendas", "tipo": "despesa", "itens": [
                "Comissões", "Frete de Vendas"
            ]},
            {"nome": "Custos com Produção", "tipo": "despesa", "itens": [
                "Mão de Obra Direta", "Energia Produção"
            ]}
        ],
        "custos_fixos": [
            {"nome": "Gastos com Pessoal", "tipo": "despesa", "itens": [
                "Folha Salarial", "Encargos Sociais", "Benefícios"
            ]},
            {"nome": "Gastos com Ocupação", "tipo": "despesa", "itens": [
                "Aluguel", "Condomínio", "IPTU"
            ]},
            {"nome": "Gastos com Serviços de Terceiros", "tipo": "despesa", "itens": [
                "Contabilidade", "Advocacia", "TI/Sistemas"
            ]},
            {"nome": "Gastos Operacionais", "tipo": "despesa", "itens": [
                "Material de Escritório", "Telefone/Internet"
            ]},
            {"nome": "Gastos Financeiros", "tipo": "despesa", "itens": [
                "Juros Bancários", "Tarifas Bancárias", "IOF"
            ]},
            {"nome": "Gastos com Veículos", "tipo": "despesa", "itens": [
                "Combustível", "Manutenção Veículos", "Seguro Veículos"
            ]},
            {"nome": "Despesas com Materiais e Equipamentos", "tipo": "despesa", "itens": [
                "Manutenção de Equipamentos", "Depreciação"
            ]},
            {"nome": "Gastos Administrativos", "tipo": "despesa", "itens": [
                "Viagens", "Representação"
            ]}
        ],
        "resultado_nao_operacional": [
            {"nome": "Receitas não Operacionais", "tipo": "receita", "itens": [
                "Rendimentos Financeiros", "Outras Receitas"
            ]},
            {"nome": "Gastos não Operacionais", "tipo": "despesa", "itens": [
                "Multas e Juros", "Perdas"
            ]},
            {"nome": "Investimentos", "tipo": "despesa", "itens": [
                "Aquisição de Ativos", "Melhorias"
            ]}
        ]
    }
    
    for categoria_id, subcategorias in estrutura_padrao.items():
        for subcat in subcategorias:
            # Verificar se subcategoria já existe
            categoria_code = f"{categoria_id}|2|"
            existing = supabase.table("plano_contas").select("*").eq("user_id", user_id).eq("nome", subcat["nome"]).eq("categoria", categoria_code).execute()
            
            if not existing.data:
                # Criar subcategoria (nível 2)
                subcat_id = str(uuid.uuid4())
                novo_subcat = {
                    "id": subcat_id,
                    "user_id": user_id,
                    "nome": subcat["nome"],
                    "tipo": subcat["tipo"],
                    "categoria": categoria_code,  # formato: "categoria_dre|nivel|parent_id"
                    "created_at": datetime.utcnow().isoformat()
                }
                result = supabase.table("plano_contas").insert(novo_subcat).execute()
                planos_criados.append(result.data[0])
                
                # Criar itens (nível 3)
                for item_nome in subcat.get("itens", []):
                    item_id = str(uuid.uuid4())
                    item_categoria = f"{categoria_id}|3|{subcat_id}"
                    novo_item = {
                        "id": item_id,
                        "user_id": user_id,
                        "nome": item_nome,
                        "tipo": subcat["tipo"],
                        "categoria": item_categoria,
                        "created_at": datetime.utcnow().isoformat()
                    }
                    result = supabase.table("plano_contas").insert(novo_item).execute()
                    planos_criados.append(result.data[0])
    
    return {
        "message": f"Plano de contas padrão criado com sucesso. {len(planos_criados)} contas criadas.",
        "planos_criados": planos_criados
    }

# ============================================
# ROTAS DE PLANEJAMENTO ORÇAMENTÁRIO
# ============================================

@app.get("/api/planejamento")
async def get_planejamento(
    mes: Optional[int] = None,
    ano: Optional[int] = None,
    user_id: str = Depends(get_current_user)
):
    supabase = get_supabase()
    query = supabase.table("planejamento_orcamentario").select("*, plano_contas(*)").eq("user_id", user_id)
    
    if mes:
        query = query.eq("mes", mes)
    if ano:
        query = query.eq("ano", ano)
    
    result = query.order("ano, mes").execute()
    return result.data

@app.post("/api/planejamento")
async def create_planejamento(plan: PlanejamentoCreate, user_id: str = Depends(get_current_user)):
    try:
        supabase = get_supabase()
        
        # Verificar se já existe planejamento para esse período e plano de contas
        existing = supabase.table("planejamento_orcamentario").select("*").eq("user_id", user_id).eq("mes", plan.mes).eq("ano", plan.ano).eq("plano_contas_id", plan.plano_contas_id).execute()
        
        if existing.data:
            # Upsert: atualizar o existente ao invés de dar erro
            existing_id = existing.data[0]["id"]
            result = supabase.table("planejamento_orcamentario").update({
                "valor_planejado": plan.valor_planejado
            }).eq("id", existing_id).execute()
            return result.data[0]
        
        novo_plan = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "mes": plan.mes,
            "ano": plan.ano,
            "plano_contas_id": plan.plano_contas_id,
            "valor_planejado": plan.valor_planejado,
            "created_at": datetime.utcnow().isoformat()
        }
        
        result = supabase.table("planejamento_orcamentario").insert(novo_plan).execute()
        return result.data[0]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao salvar planejamento: {str(e)}")

@app.post("/api/planejamento/batch")
async def batch_planejamento(items: List[PlanejamentoCreate], user_id: str = Depends(get_current_user)):
    """Salva múltiplos planejamentos de uma vez (batch) - muito mais rápido"""
    try:
        supabase = get_supabase()
        
        # Buscar todos os planejamentos existentes do ano de uma vez
        anos = set(item.ano for item in items)
        existing_map = {}
        for ano in anos:
            existing = supabase.table("planejamento_orcamentario").select("id, mes, ano, plano_contas_id").eq("user_id", user_id).eq("ano", ano).execute()
            for e in existing.data:
                key = f"{e['plano_contas_id']}-{e['mes']}-{e['ano']}"
                existing_map[key] = e["id"]
        
        # Separar em inserts, updates e deletes
        to_insert = []
        updates_done = 0
        deletes_done = 0
        
        for item in items:
            key = f"{item.plano_contas_id}-{item.mes}-{item.ano}"
            existing_id = existing_map.get(key)
            
            if existing_id:
                if item.valor_planejado > 0:
                    supabase.table("planejamento_orcamentario").update({
                        "valor_planejado": item.valor_planejado
                    }).eq("id", existing_id).execute()
                    updates_done += 1
                else:
                    supabase.table("planejamento_orcamentario").delete().eq("id", existing_id).execute()
                    deletes_done += 1
            elif item.valor_planejado > 0:
                to_insert.append({
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "mes": item.mes,
                    "ano": item.ano,
                    "plano_contas_id": item.plano_contas_id,
                    "valor_planejado": item.valor_planejado,
                    "created_at": datetime.utcnow().isoformat()
                })
        
        # Inserir todos de uma vez (batch insert)
        inserts_done = 0
        if to_insert:
            # Supabase suporta batch insert
            batch_size = 50
            for i in range(0, len(to_insert), batch_size):
                batch = to_insert[i:i + batch_size]
                supabase.table("planejamento_orcamentario").insert(batch).execute()
                inserts_done += len(batch)
        
        return {
            "message": f"Batch salvo com sucesso",
            "inserts": inserts_done,
            "updates": updates_done,
            "deletes": deletes_done,
            "total": inserts_done + updates_done + deletes_done
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao salvar batch: {str(e)}")

@app.put("/api/planejamento/{plan_id}")
async def update_planejamento(plan_id: str, plan: PlanejamentoUpdate, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Verificar propriedade
    result = supabase.table("planejamento_orcamentario").select("*").eq("id", plan_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Planejamento não encontrado")
    
    update_data = plan.dict(exclude_unset=True)
    result = supabase.table("planejamento_orcamentario").update(update_data).eq("id", plan_id).execute()
    return result.data[0]

@app.delete("/api/planejamento/{plan_id}")
async def delete_planejamento(plan_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    
    # Verificar propriedade
    result = supabase.table("planejamento_orcamentario").select("*").eq("id", plan_id).eq("user_id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Planejamento não encontrado")
    
    supabase.table("planejamento_orcamentario").delete().eq("id", plan_id).execute()
    return {"message": "Planejamento excluído com sucesso"}

@app.get("/")
async def root():
    return {"message": "Sistema Financeiro Industrial API", "status": "online"}

@app.get("/health")
async def health():
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}
