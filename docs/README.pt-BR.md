# vow

**Prove um passo. Ganhe todas as histórias.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · **Português** · [Deutsch](README.de.md)

`vow` é uma biblioteca para [Rattle](https://github.com/anthropics/rattle), a linguagem verificada da Anthropic, parecida com Rust. Ela serve para processos que precisam cumprir uma promessa: pedidos, reembolsos, assinaturas, cupons.

- Os ingressos são comprados **no máximo uma vez**, por mais que o banco repita o aviso.
- **Não volta mais dinheiro** do que entrou.
- Depois de um cancelamento, **nada** é cobrado.

Você prova que um único passo cumpre a promessa. A biblioteca prova que qualquer história de comandos a cumpre, com repetições, atrasos e reinícios, em qualquer ordem.

> [!WARNING]
> Isto é um experimento. Rattle é uma prévia de pesquisa, sem manutenção nem auditoria. Não confie dinheiro de verdade a ela.

**Conteúdo:** [Por quê](#por-quê) · [Como funciona](#como-funciona) · [Início rápido](#início-rápido) · [Seu primeiro processo](#seu-primeiro-processo) · [Promessas](#promessas) · [Exemplos](#exemplos) · [Usando no seu serviço](#usando-no-seu-serviço) · [O que não está provado](#o-que-não-está-provado) · [Perguntas frequentes](#perguntas-frequentes) · [Estrutura](#estrutura)

## Por quê

Código de pagamento raramente quebra quando tudo dá certo. Ele quebra quando o banco envia o mesmo aviso duas vezes, quando um cancelamento chega antes do pagamento ou quando um servidor cai logo depois de pedir um reembolso. Os testes experimentam algumas dessas ordens de eventos, mas sempre há mais ordens do que testes.

Com `vow`, você escreve a regra uma única vez, como uma promessa. O compilador então a prova para qualquer ordem dos eventos, ou se recusa a construir o programa e geralmente mostra valores que a quebram.

## Como funciona

Um processo é um **estado**, os **comandos** que chegam e os **efeitos** que saem. Uma função pura, o **passo**, recebe um estado e um comando, e devolve o próximo estado e um efeito.

```mermaid
flowchart LR
    C["História de comandos"] --> S["Passo (você escreve)"]
    S --> E["Efeitos"]
    S -- "próximo estado" --> S
    P["Prova sobre um passo (você)"] --> V["vow"]
    V --> T["A promessa vale para toda história"]
```

**Uma promessa é um orçamento.** Cada efeito gasta uma parte, alguns podem repor, e nenhum passo pode deixá-lo no vermelho. "No máximo 3 descontos" é um orçamento de 3 que nada repõe. "Nunca devolver mais do que foi pago" é um orçamento vazio que só um pagamento repõe.

Se nenhum passo consegue estourar o orçamento, nenhuma história consegue. Esse é o teorema que `vow` prova para você.

## Início rápido

Você precisa de Linux x86-64 com AVX2, Python 3.9 ou mais recente, `curl`, `zstd`, cerca de 5 GB de disco e alguns GB de memória livre.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

`setup.sh` baixa um compilador pré-compilado não oficial, já que a Anthropic não publica binários, e confere o SHA-256 com o valor que várias pessoas obtiveram ao compilar o mesmo commit por conta própria. `check.sh` leva cerca de um minuto.

## Seu primeiro processo

Vamos criar um cupom que dá desconto só até o limite permitido. Comece pelo modelo:

```sh
tools/new.sh promo
```

A versão pronta está em [`examples/coupon`](../examples/coupon), para você comparar.

**1. Escreva o passo** em `src/main.rt`. É código comum, parecido com Rust.

```rust
#[derive(Clone, Copy)]
pub enum Command { Use }

#[derive(Clone, Copy)]
pub enum Effect { Nothing, Discount }

#[derive(Clone, Copy)]
pub struct State { left: u32 }

impl Process for State {
    type Command = Command;
    type Effect = Effect;
    ghost valid = { specs.Valid };
    ghost step = { specs.step };

    #[total]
    fn apply(self, command: Command) -> (State, Effect) {
        match command {
            Command::Use => {
                if self.left == 0 {
                    return (self, Effect::Nothing);
                }
                (State { left: self.left - 1 }, Effect::Discount)
            }
        }
    }
}
```

Isso substitui os tipos e o passo do modelo.

**2. Escreva a promessa** como contrato de uma função no mesmo arquivo. Ele diz que, para qualquer limite e qualquer história, a soma dos descontos não passa do limite. `main` só experimenta uma vez.

```rust
#[total]
pub fn decide(limit: u32, history: &[Command]) -> Vec<Effect>
    ensures limited { specs.total specs.discounts result ≤ limit }
{
    vow::run(State { left: limit }, history)
}

fn main() -> u8 {
    let out = decide(2, &[Command::Use, Command::Use, Command::Use]);
    match out.get(2) {
        Some(Effect::Nothing) => 0,
        _ => 1,
    }
}
```

**3. Diga o mesmo na especificação**, em `specs/Lib.antt`. É este arquivo que uma pessoa revisa. Ele traz o passo outra vez, agora como matemática, e o que a promessa conta. A compilação prova que o seu código faz exatamente isso.

```antt
-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.Nothing) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts = elim [ types.Effect.Discount ↦ 1 | types.Effect.Nothing ↦ 0 ]
```

**4. Dê nome ao orçamento e prove um passo** em `proofs/Lib.antt`. Aqui o orçamento é só o que resta do limite. `grind_qf` é uma tática que percorre os casos sozinha.

```antt
-- The budget is what is left of the limit.
abbrev left : State → ℕ
left state = state.left

-- The one thing to prove: a single step doesn't overdraw it.
limited : Affords step Valid left discounts (λ _. 0)
limited state command ok = grind_qf

pub decide-returns-clause-limited {𝓁} : decide-returns-clause-limited-goal {𝓁}
decide-returns-clause-limited known =
    rw known.run.ensures.value (
      at_most step Valid left discounts stays limited _ known.args.history.now omega known.args.limit omega)
```

As últimas linhas entregam isso a `at_most`, um dos teoremas da biblioteca, que faz o resto.

As importações no começo deste arquivo ainda têm os nomes do modelo, então troque dois deles: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

Agora compile e execute:

```sh
tools/build.py examples/promo
bin/promo && echo works
```

**Depois, quebre.** Faça o uso não custar nada: escreva `left: self.left` no código e `left = state.left` na especificação. Os dois continuam de acordo, mas a promessa deixou de valer, e a compilação falha:

```text
[FAILED] promo theorem 2.6s
24 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Ele achou o caso sozinho: resta um uso, um desconto é dado e ainda resta um uso.

## Promessas

| Promessa | Teorema | O que você prova sobre um passo |
|---|---|---|
| No máximo *N* vezes | `at_most` | Cada efeito cabe no que resta de *N* |
| Não sai mais do que entra | `covered` | O orçamento começa vazio e só as entradas o repõem |
| Silêncio depois de um comando | `silent` | O comando inicia o silêncio e nenhum comando permitido o quebra |
| Silêncio até um comando | `still` | O mesmo, desde o começo |
| Um reinício não muda nada | `resumes` | Nada: vale para todo processo |

Elas estão em [`Promises.antt`](../vow/lemmas/Promises.antt), com comentários em inglês. O código está em [`lib.rt`](../vow/src/lib.rt): o trait `Process`, `run`, que transforma uma história em efeitos, e `recover`, que a transforma em um estado.

## Exemplos

| Exemplo | O que está provado |
|---|---|
| [`coupon`](../examples/coupon) | Um código não dá mais descontos do que o seu limite. |
| [`order`](../examples/order) | Os ingressos são comprados no máximo uma vez. Os reembolsos nunca passam do que foi pago. |
| [`subscription`](../examples/subscription) | Cada período é cobrado no máximo uma vez, e nenhum entre um cancelamento e uma retomada. |
| [`refund`](../examples/refund) | O banco é acionado no máximo uma vez, por no máximo o preço, e nunca antes de o fornecedor do ingresso concordar. |

Em cada um, leia `specs/Lib.antt` e as linhas `ensures` em `src/main.rt`. O resto a máquina verifica.

## Usando no seu serviço

`order`, `subscription` e `refund` também são programas que leem comandos como texto e imprimem efeitos, então qualquer linguagem pode chamá-los. Há um pequeno [cliente em Python](../python/vow_client.py):

```python
from vow_client import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand",)
```

Na segunda chamada, o host caiu depois de `send_back` e não sabe se o banco recebeu o pedido. O núcleo não aciona o banco de novo: ele pede que uma pessoa verifique.

O host, que é o seu serviço, precisa seguir uma ordem: **guardar o comando, perguntar ao núcleo, executar o efeito.** Esta é a parte central de [`example_host.py`](../python/example_host.py), que você pode executar:

```python
def refund(db, ticket, price, provider, bank):
    """Starts a refund, or goes on with one that a crash cut short."""
    while True:
        store(db, ticket, "next")  # 1. store the command
        effect = core.decide(f"external {price}", history(db, ticket))  # 2. ask the core
        if effect[0] == "ask_provider":  # 3. perform the effect, and store the answer
            accepted = provider(ticket)
            store(db, ticket, "provider_accepted" if accepted else "provider_refused")
            if not accepted:
                return "refused"
        elif effect[0] == "send_back":
            store(db, ticket, "bank_done" if bank(ticket, effect[1]) else "bank_failed")
            return "sent"
        elif effect[0] == "check_by_hand":
            return "a person has to ask the bank"
        else:
            return "finished before"
```

Se cair em qualquer ponto, chame de novo. O núcleo continua a partir dos comandos guardados.

## O que não está provado

- **O host.** O núcleo só decide. Ele não tem como saber se um comando foi guardado ou se um efeito foi executado, então o host precisa perceber os efeitos que uma queda deixou pendentes.
- **O que você não prometeu.** Uma promessa fraca também é provada. Leia os contratos e quebre o seu código de propósito, como faz [`test_mutants.py`](../tests/test_mutants.py).
- **O texto em volta do núcleo.** `host.rt` tem prova de segurança de memória. Que ele lê e imprime a coisa certa é apenas testado.
- **Rattle.** Você confia no front end, no verificador de provas e no modelo de x86 dela, que [têm falhas conhecidas](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), e aqui também no compilador pré-compilado e nas provas da biblioteca padrão gravadas nele.

## Perguntas frequentes

**Posso usar em produção?** Não para decidir sobre dinheiro de verdade. Você pode rodá-lo ao lado do seu código, comparar os dois e registrar as diferenças.

**Preciso saber escrever provas?** Menos do que parece. Nos exemplos, quase todo fato sobre um passo é uma única chamada de tática, e o modelo já traz o resto. O difícil é escolher a promessa e o orçamento certos.

**Por que não só escrever testes?** Faça os dois. Os testes conferem as histórias em que você pensou. Uma prova cobre todas, mas só naquilo que você prometeu.

**É rápido?** Uma chamada a partir do Python leva cerca de meio milissegundo em um notebook, quase tudo para iniciar o programa. Cada chamada repete a história inteira, então isso serve para um pedido com dezenas de comandos, e não para um log com milhões.

**O estado pode ter uma lista?** Ainda não, porque estados e comandos precisam ser `Copy`. Use um processo para cada item, como `refund` faz para cada ingresso.

**E macOS, Windows ou ARM?** Não são suportados aqui.

**Uma prova falha e não vejo o motivo.** Olhe primeiro os valores na mensagem, pois muitas vezes são um erro real. Se forem impossíveis, falta um fato à prova: coloque-o em `Valid`, que é o que sempre vale para o estado. O [guia da própria Rattle para escrever provas](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) é uma boa referência.

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `vow/` | A biblioteca: código, especificações, lemas e provas |
| `examples/`, `template/` | Os processos acima e o começo do seu |
| `python/` | O cliente e um exemplo de host |
| `tests/` | Histórias aleatórias contra modelos simples, entradas malformadas e erros plantados |
| `tools/` | O instalador, a ferramenta de modelos e uma compilação sem Bazel |

`./check.sh` prova e testa tudo. `./check.sh --full` também planta erros, e cada um precisa ser recusado.

## Licença

[Apache-2.0](../LICENSE). Este projeto não é oficial e não tem vínculo com a Anthropic.
