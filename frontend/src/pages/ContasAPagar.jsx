import React from 'react';
import ContasSection from './ContasSection';

const CONFIG = {
  storageKey: 'projecao_contas_pagar_v1',
  prefix: 'cp',
  viewTestid: 'contas-pagar-view',
  chartTitle: 'Contas a pagar por período',
  lineColor: '#dc2626',
  lineName: 'Total a pagar',
  dateLabel: 'Vencimento',
  previsaoLabel: 'Previsão de pagamento',
  totalLabel: 'Total a Pagar',
  doneLabel: 'Pago',
  atrasadoLabel: 'vencida',
  tipoPlano: 'despesa',
  descricaoPlaceholder: 'Ex: Fornecedor XYZ - NF 123',
  categorias: ['Fornecedores', 'Salários', 'Impostos', 'Aluguel', 'Energia', 'Água', 'Internet/Telefone', 'Empréstimos', 'Manutenção', 'Outros'],
  isolamentoText: 'Estas contas são apenas para simulação/controle nesta aba e não afetam os relatórios do sistema. Salvas na sua conta e disponíveis em qualquer computador ou celular.',
};

export default function ContasAPagar() {
  return <ContasSection config={CONFIG} />;
}
