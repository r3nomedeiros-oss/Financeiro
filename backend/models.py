from pydantic import BaseModel, EmailStr
from typing import Any, Optional
from datetime import date, datetime
from decimal import Decimal

# Auth Models
class UserRegister(BaseModel):
    email: EmailStr
    password: str
    nome: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str
    user: dict

# Conta Bancária Models
class ContaBancariaCreate(BaseModel):
    nome: str
    saldo_inicial: float

class ContaBancariaUpdate(BaseModel):
    nome: Optional[str] = None
    saldo_inicial: Optional[float] = None
    saldo_atual: Optional[float] = None

# Plano de Contas Models - Estrutura Hierárquica de 3 níveis
# Nível 1: Categoria (fixa) - ex: Custos Fixos
# Nível 2: Subcategoria (editável) - ex: Gastos com Pessoal
# Nível 3: Item/Conta (editável) - ex: Folha Salarial

class PlanoContasCreate(BaseModel):
    nome: str
    tipo: str  # 'receita' ou 'despesa'
    categoria: Optional[str] = None  # Código da categoria DRE (nível 1)
    nivel: int = 2  # 1=categoria fixa, 2=subcategoria, 3=item
    parent_id: Optional[str] = None  # ID do pai (para níveis 2 e 3)

class PlanoContasUpdate(BaseModel):
    nome: Optional[str] = None
    tipo: Optional[str] = None
    categoria: Optional[str] = None
    nivel: Optional[int] = None
    parent_id: Optional[str] = None

# Movimentação Models
class MovimentacaoCreate(BaseModel):
    data: str  # formato: YYYY-MM-DD
    tipo: str  # 'entrada' ou 'saida'
    plano_contas_id: str
    complemento: Optional[str] = None
    conta_bancaria_id: str
    valor: float

class MovimentacaoUpdate(BaseModel):
    data: Optional[str] = None
    tipo: Optional[str] = None
    plano_contas_id: Optional[str] = None
    complemento: Optional[str] = None
    conta_bancaria_id: Optional[str] = None
    valor: Optional[float] = None

# Planejamento Orçamentário Models
class PlanejamentoCreate(BaseModel):
    mes: int  # 1-12
    ano: int
    plano_contas_id: str
    valor_planejado: float

class PlanejamentoUpdate(BaseModel):
    valor_planejado: Optional[float] = None

# Projeções de fluxo de caixa (dados simulados por usuário)
class ProjecaoUpdate(BaseModel):
    chave: str
    dados: Any

class ReorderItem(BaseModel):
    id: str
    ordem: int
class DashboardFilters(BaseModel):
    mes: Optional[int] = None
    ano: Optional[int] = None
