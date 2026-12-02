import os
from supabase import create_client, Client
from dotenv import load_dotenv

# Carregar .env do diretório backend (funciona local e no Vercel)
_dir = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_dir, '.env'))

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or SUPABASE_KEY

if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("SUPABASE_URL e SUPABASE_KEY devem estar definidos no .env")

# Cliente padrão: mantém login e dados já existentes funcionando com a chave atual.
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
# Cliente administrativo: usado somente para a tabela de projeções protegida por RLS.
supabase_admin: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

def get_supabase() -> Client:
    return supabase

def get_supabase_admin() -> Client:
    return supabase_admin
