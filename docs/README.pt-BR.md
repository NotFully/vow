# vow

**Prove um passo. A promessa vale para qualquer histórico.**

[![check](https://github.com/NotFully/vow/actions/workflows/check.yml/badge.svg)](https://github.com/NotFully/vow/actions/workflows/check.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)
![status](https://img.shields.io/badge/status-experiment-orange)

[English](../README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · **Português** · [Deutsch](README.de.md)

- **Você escreve em Rattle?** Use o `vow`, a biblioteca: o compilador prova que o seu processo cumpre as promessas.
- **Você escreve em Python?** Use o [`vow-check`](CHECK.md), `pip install vow-check`: ele derruba o seu código, repete mensagens e provoca corridas para descobrir onde ele quebra. Não é preciso ter Rattle.

`vow` é uma biblioteca para [Rattle](https://github.com/anthropics/rattle), a linguagem da Anthropic parecida com Rust cujo compilador verifica provas sobre o seu código. Ela serve para processos em que algo nunca pode acontecer duas vezes, vezes demais, tarde demais ou sem permissão: reservas, aprovações, tarefas, pagamentos, as ações de um agente de IA.

- Um assento, uma mesa ou um nome de usuário tem **um só dono por vez**. Quem ouviu "é seu até as oito" pode confirmar até as oito.
- Uma ação perigosa só roda **depois de um sim** àquela mesma pergunta, e uma única vez.
- Uma tarefa é tentada **tantas vezes quanto você permitir** e não mais, e nunca de novo depois que um worker diz que ela está pronta.
- Nunca se devolve **mais dinheiro** do que foi pago, por mais que o banco repita o aviso.

Você prova que um único passo cumpre a promessa. A biblioteca prova que qualquer histórico de comandos a cumpre, com repetições, atrasos e reinícios, em qualquer ordem.

> [!WARNING]
> Isto é um experimento. Rattle é uma prévia de pesquisa, sem manutenção nem auditoria. Não confie dinheiro de verdade a ela.

**Conteúdo:** [Por quê](#por-quê) · [Como funciona](#como-funciona) · [Início rápido](#início-rápido) · [Verifique o seu próprio código](#verifique-o-seu-próprio-código) · [Para que serve](#para-que-serve) · [Seu primeiro processo](#seu-primeiro-processo) · [Promessas](#promessas) · [Exemplos](#exemplos) · [Usando no seu serviço](#usando-no-seu-serviço) · [Compilando com Bazel](#compilando-com-bazel) · [O que não está provado](#o-que-não-está-provado) · [Perguntas frequentes](#perguntas-frequentes) · [Estrutura](#estrutura)

## Por quê

Esse tipo de código raramente quebra quando tudo dá certo. Ele quebra quando um aviso chega duas vezes, quando um cancelamento chega antes do pagamento, quando dois clientes querem o mesmo assento ou quando um servidor cai no meio do caminho. Os testes experimentam algumas dessas ordens de eventos, mas sempre há mais ordens do que testes.

Com `vow`, você escreve a regra uma única vez, como uma promessa. O compilador então a prova para qualquer ordem dos eventos, ou se recusa a compilar o programa e muitas vezes mostra valores que a quebram.

## Como funciona

Um processo é um **estado**, os **comandos** que chegam e os **efeitos** que saem. Uma função pura, o **passo**, recebe um estado e um comando, e devolve o próximo estado e um efeito.

```text
histórico de comandos     →  seu passo  →  efeitos
sua prova sobre um passo  →  vow        →  a promessa vale para todo o histórico
```

**Uma promessa é um orçamento.** Cada efeito gasta uma parte, um comando pode repor, e nenhum passo pode deixá-lo no vermelho. "No máximo 3 descontos" é um orçamento de 3 que nada repõe. "Nunca devolver mais do que foi pago" é um orçamento vazio que só os pagamentos repõem.

Se nenhum passo consegue estourar o orçamento, nenhum histórico consegue. Esse é o teorema que `vow` prova para você.

## Início rápido

Você precisa de Linux x86-64 com AVX2, Python 3.9 ou mais recente, `curl`, `zstd`, cerca de 5 GB de disco e alguns GB de memória livre.

```sh
git clone https://github.com/NotFully/vow && cd vow
tools/setup.sh
./check.sh
```

A Anthropic não publica binários, então `setup.sh` baixa o compilador do [rattleup](https://github.com/mikamika06/rattleup), uma compilação não oficial. Ele confere o SHA-256 que [várias pessoas](https://github.com/anthropics/rattle/issues/13) obtiveram ao compilar o mesmo commit por conta própria. `check.sh` leva alguns minutos.

## Verifique o seu próprio código

O seu código sobrevive a uma queda, a uma mensagem repetida e a uma corrida? O `vow-check` é um pacote Python que descobre isso, e você não escreve nenhuma regra. Ele roda o **seu** código em alguns workers, para-os em qualquer linha e antes das consultas ao banco de dados, derruba-os e envia mensagens duas vezes. Depois compara o final com o que as mesmas mensagens deixam quando nada dá errado. Não é preciso ter Rattle, compilador nem provas.

```sh
pip install vow-check
```

```python
from vow_check import check_handler

def test_payments_survive_anything():
    def make(world):
        path = world.folder / "shop.db"
        wallet.set_up(path)                                    # empty storage, new for each run
        handle = lambda message: wallet.top_up(path, message.id)   # your code
        state = lambda: wallet.balances(path)                  # what your storage holds
        return handle, state

    check_handler(make)
```

```text
The end is one that no calm run gives.
  It is           [(200,)]
  One at a time:  [(100,)]

  1. worker 1 gets message-1
  2. worker 2 gets message-1 again
  3. worker 1 stands still
       at wallet.py:19  `db.execute("UPDATE wallet SET balance = balance + 100")`
  4. worker 2 comes to its end
  5. worker 1 ends with IntegrityError: UNIQUE constraint failed: seen.id
```

`check_handler` compara o seu código com ele mesmo, então não vê o que está errado até em um dia tranquilo. Quando há dinheiro ou reservas em jogo, quem julga é um núcleo **provado**: `check_job` para o que não pode ser feito duas vezes, como um e-mail ou uma chamada ao banco, `check_refund` para dinheiro devolvido, `check_order` para o que é enviado depois de pago, `check_booking` para o que só um cliente por vez pode ter, `check_approval` para o que antes precisa do sim de uma pessoa, `check_subscription` para o que é cobrado todo mês, `check_agent` para o orçamento e a parada de um agente de IA e `check_limit` para o que existe em quantidade limitada. `check_rule` aceita uma regra sua. `vow-check log events.jsonl` procura os mesmos erros em um log do que já aconteceu, seja qual for a linguagem do serviço.

Por padrão, os workers são threads. Com `processes=True`, em `check_handler` e `check_rule`, eles são [processos reais](CHECK.md#real-processes) que morrem com `kill -9`, o que também encontra um arquivo de trava que ninguém remove e um `threading.Lock` que protege um único processo.

`world.proxy("localhost:5432")` fica entre o seu código e o banco de dados e [corta a conexão](CHECK.md#cut-connections): antes de uma requisição chegar, ou depois que o `COMMIT` foi concluído e antes da resposta. Funciona com Postgres, Redis e HTTP.

Ele percorre um a um os lugares onde parar e tenta outros ao acaso. "Nada encontrado" é um bom sinal, e não uma prova. No macOS, no Windows e em ARM, quem julga são modelos comuns das mesmas regras. O resto está no [guia](CHECK.md) (em inglês).

## Para que serve

Procure uma frase com "nunca" ou "no máximo" sobre uma única coisa que tenha vida própria.

| Seu caso | Comece por |
|---|---|
| Um assento numerado, uma mesa, um quarto de hotel por uma noite, uma consulta em horário fixo, um nome de usuário | [`booking`](../examples/booking) |
| Produtos de um estoque, conexões, licenças: muitas coisas iguais | [`stock`](../examples/stock) |
| Uma implantação, um pagamento ou uma exclusão que precisa de um sim a cada vez | [`approval`](../examples/approval) |
| Uma tarefa em uma fila, um webhook a entregar, um e-mail a enviar, qualquer coisa com novas tentativas | [`job`](../examples/job) |
| Um orçamento e permissões de uso único para o que um agente de IA ou um script pede ao seu host | [`agent`](../examples/agent) |
| Um limite de usos: cupons, convites, testes grátis | [`coupon`](../examples/coupon) |
| Algo periódico que as pessoas podem parar: cobranças, boletins, lembretes | [`subscription`](../examples/subscription) |
| Dinheiro que entra e é devolvido | [`order`](../examples/order), [`refund`](../examples/refund) |

`tools/new.sh NOME EXEMPLO` começa o seu a partir de uma cópia de qualquer um deles.

Não serve para tudo:

- **"No fim, vai acontecer."** Ela prova que uma tarefa não começa mais de cinco vezes, e não que ela um dia dê certo.
- **Regras sobre muitas coisas ao mesmo tempo.** O estado ainda não pode ter uma lista. Quatro assentos juntos são quatro reservas, e o seu host precisa largar todas se não conseguir cada uma.
- **Cálculos, relatórios e buscas.** Eles não têm comandos nem promessas.

## Seu primeiro processo

Vamos criar um cupom que só dá desconto tantas vezes quanto o limite permite. Comece pelo modelo:

```sh
tools/new.sh promo
```

Ele tem quatro arquivos. Em cada um, você mantém o começo e substitui o final. Copie daqui os símbolos incomuns. A versão pronta está em [`examples/coupon`](../examples/coupon).

**1. Escreva o passo.** Em `src/main.rt`, substitua tudo o que está abaixo de `use vow::Process;` por este bloco e pelo seguinte.

```rust
#[derive(Clone, Copy)]
pub enum Command { Use }

#[derive(Clone, Copy)]
pub enum Effect { Discount, UsedUp }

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
                    return (self, Effect::UsedUp);
                }
                (State { left: self.left - 1 }, Effect::Discount)
            }
        }
    }
}
```

**2. Escreva as promessas** como contrato de uma função. `is` diz que o programa segue a especificação e começa no estado certo. `limited` diz que, para qualquer limite e qualquer histórico, a soma dos descontos não passa do limite. `main` o executa como programa, com as palavras do passo 5.

```rust
/// This holds for every limit and every history.
#[total]
pub fn decide(limit: u32, history: &[Command]) -> Vec<Effect>
    ensures is { result ≡ specs.effects specs.step (specs.start limit) history.now }
    ensures limited { specs.total specs.discounts result ≤ limit }
{
    vow::run(State { left: limit }, history)
}

#[unconfined]
#[partial]
fn main() -> u8 {
    host::serve()
}
```

**3. Diga o que é correto.** Em `specs/Lib.antt`, substitua tudo o que está abaixo de `Valid _ = ⊤`. Aqui estão outra vez o estado inicial e o passo, agora como matemática, e o que a promessa conta.

```antt
abbrev pub start : ℕ → State
start limit = record { left = limit }

-- The same step as `apply`, which the build compares with the code.
abbrev pub step : State → Command → State × Effect
step state types.Command.Use =
    cond (eqb state.left 0) (state, types.Effect.UsedUp) (record { left = state.left - 1 }, types.Effect.Discount)

-- What the promise counts.
abbrev pub discounts : Effect → ℕ
discounts types.Effect.Discount = 1
discounts types.Effect.UsedUp = 0
```

**4. Dê nome ao orçamento e prove um passo.** Em `proofs/Lib.antt`, substitua tudo o que está abaixo de `stays _ _ _ = tt`. Aqui o orçamento é só o que resta do limite.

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
      at_most step Valid left discounts stays limited _ known.args.history.now tt known.args.limit omega)
```

As importações no começo deste arquivo ainda têm os nomes do modelo, então troque dois deles: `notices` → `discounts`, `decide-returns-clause-once-goal` → `decide-returns-clause-limited-goal`.

**5. Dê palavras a ele**, para que qualquer linguagem possa usá-lo. Em `src/host.rt`, substitua tudo o que está abaixo da linha que começa com `use crate::`. A biblioteca cuida do resto da leitura e da impressão.

```rust
fn start(line: &str) -> Option<u32> {
    line.strip_prefix("coupon ")?.parse().ok()
}

fn command(line: &str) -> Option<Command> {
    if line == "use" { Some(Command::Use) } else { None }
}

fn show(effect: Effect) -> String {
    match effect {
        Effect::Discount => String::from("discount"),
        Effect::UsedUp => String::from("used_up"),
    }
}

#[unconfined]
pub fn serve() -> u8 {
    vow::text::serve(start, command, |limit, history| decide(limit, history), show)
}
```

| Você escreveu | Significa |
|---|---|
| `ensures` | O que vale sempre que a função retorna |
| `#[total]` | A função sempre termina e nunca entra em pânico |
| `ghost` | Só para as provas: não está no programa |
| `Affords step Valid left discounts (λ _. 0)` | Nenhum passo gasta mais `discounts` do que resta em `left`, e nenhum comando repõe nada |
| `grind_qf`, `omega`, `tt` | "Ache a prova você mesmo": por casos, por aritmética ou porque não há nada a provar |
| `known.run.ensures.value` | O que o contrato de `vow::run` garante sobre esta chamada |
| `at_most` | O teorema da biblioteca que leva de um passo a qualquer histórico |

Agora compile e pergunte sobre três usos de um cupom com limite 2:

```sh
tools/build.py examples/promo
printf 'coupon 2\nuse\nuse\nuse\n\n' | bin/promo   # discount, discount, used_up
```

**Depois, quebre.** Faça com que usar o cupom não custe nada: escreva `left: self.left` no código e `left = state.left` na especificação. Os dois continuam de acordo, mas a promessa deixou de valer, e a compilação falha. Resumindo:

```text
[FAILED] promo theorem 4.2s
29 | limited state command ok = grind_qf
      The hypotheses hold, and the goal fails, where it asks for
      `left (step state command).0 + discounts (step state command).1 ≤ left state + 0`,
      at `left (step state command).0` = `1`, `discounts (step state command).1` = `1`,
         `command` = `Use`, `state.left` = `1`, ...
```

Ele achou o caso sozinho: resta um uso, um desconto é dado e ainda resta um uso.

## Promessas

| Promessa | Teorema | O que você prova sobre um passo | Veja |
|---|---|---|---|
| No máximo *N* vezes | `at_most` | Cada efeito cabe no que resta de *N* | [`coupon`](../examples/coupon) |
| Não sai mais do que entra | `covered` | Os efeitos só gastam o que os comandos trouxeram | [`order`](../examples/order) |
| O mesmo em qualquer parte do histórico, com *N* no começo | `kept`, `within` | O mesmo, e um limite para o que pode restar | [`refund`](../examples/refund) |
| O mesmo, mas só conta o que foi pedido **e** concedido | `settled`, `spent`, `balanced` | O mesmo, para um comando junto com a sua resposta | [`stock`](../examples/stock) |
| Silêncio depois de um comando | `silent` | O comando inicia o silêncio e nenhum comando permitido o quebra | [`subscription`](../examples/subscription) |
| Silêncio até um comando | `until` | O mesmo, desde o começo | [`refund`](../examples/refund) |
| Silêncio depois de uma resposta, como "é seu" | `since` | A resposta inicia o silêncio e nenhum comando permitido o quebra | [`booking`](../examples/booking) |
| Silêncio para sempre depois de um comando ou de uma resposta | `for_good`, `onward` | O mesmo | [`agent`](../examples/agent) |
| Depois de uma resposta, um comando posterior recebe o que foi prometido | `calm_since`, `remains` | O mesmo, e como esse comando é respondido | [`booking`](../examples/booking) |
| Comandos posteriores nunca mudam respostas anteriores | `earlier` | Nada: vale para todo processo |  |
| Um reinício não muda nada | `resumes` | Nada: vale para todo processo |  |

Elas estão em [`Promises.antt`](../vow/lemmas/Promises.antt), com comentários em inglês. O código está em [`lib.rt`](../vow/src/lib.rt): o trait `Process`, `run`, que transforma um histórico em efeitos, e `recover`, que o transforma em um estado.

## Exemplos

| Exemplo | O que está provado |
|---|---|
| [`coupon`](../examples/coupon) | Um código não dá desconto mais vezes do que o seu limite permite. |
| [`booking`](../examples/booking) | Só um cliente por vez fica com a reserva, até o prazo que lhe foi informado, e até lá ele pode confirmá-la. Nenhuma reserva dura mais do que o seu limite, por mais que se peça. Passado o prazo, a resposta não é mais sim, a menos que ele tenha confirmado ou pedido mais tempo. O que está confirmado é dele até que cancele. |
| [`stock`](../examples/stock) | Em qualquer parte do histórico, não se entrega mais do que existe, somado ao que voltou. Devoluções recusadas não contam. |
| [`approval`](../examples/approval) | Cada pergunta tem um número. A ação precisa primeiro da pergunta e depois de um sim a ela, e é permitida uma vez. Uma revogação encerra todas as perguntas feitas antes dela. |
| [`job`](../examples/job) | Ela começa no máximo tantas vezes quanto o limite diz, e mais uma para cada vez que uma pessoa permite. Enquanto uma tentativa roda, ninguém mais começa até que se diga que ela falhou. Quando um worker encarregado dela diz que está pronta, nada começa de novo. |
| [`agent`](../examples/agent) | O que ele obtém não soma mais do que o orçamento, e as ações perigosas contam pelo preço que é pago. Cada uma delas precisa primeiro de uma pergunta e depois de um sim a ela, e esse sim vale para aquela ação, por aquele custo, uma única vez. Depois de uma parada, ele não obtém nada. |
| [`order`](../examples/order) | Os ingressos são comprados no máximo uma vez, e cada reembolso é enviado no máximo uma vez. Os reembolsos nunca passam do preço nem do que o banco informou como pago, e nada é comprado nem devolvido antes de um pagamento no valor certo. Um cancelamento anterior a esse pagamento é definitivo. |
| [`subscription`](../examples/subscription) | Cada período é cobrado no máximo uma vez, e nenhum entre um cancelamento e a retomada seguinte. |
| [`refund`](../examples/refund) | O banco é acionado no máximo uma vez por tentativa, e uma nova tentativa exige que uma pessoa confirme que a anterior não enviou dinheiro. Ele nunca é acionado antes de o fornecedor do ingresso concordar. |

Para revisar um exemplo, leia primeiro as linhas `ensures` em `src/main.rt` e depois `specs/Lib.antt`: o que as promessas contam e como é o passo. Que o código faz o mesmo, a máquina verifica.

## Usando no seu serviço

Cada processo também é um programa que lê comandos como texto e imprime efeitos, então qualquer linguagem pode chamá-lo. Há um pequeno [cliente em Python](../python/vow_core):

Os programas e um diário para Python, no Linux e no macOS: `pip install vow-core`.

```python
from vow_core import Core

refund = Core("refund")
refund.decide("external 5000", ["next", "provider_accepted", "next"])          # ("send_back", 1, 5000)
refund.decide("external 5000", ["next", "provider_accepted", "next", "next"])  # ("check_by_hand", 1)
```

Na segunda chamada, o host, que é o seu serviço, caiu depois de `send_back` e não sabe se o banco recebeu o pedido. O núcleo não aciona o banco de novo: ele pede que uma pessoa verifique.

O seu próprio processo funciona do mesmo jeito: compile-o e escreva `Core("promo").decide("coupon 2", ["use"])`. As palavras são as do seu `src/host.rt`.

**O núcleo só é tão bom quanto o host ao redor dele**, e é ali que as coisas costumam dar errado. Leia [as regras para hosts](HOST.pt-BR.md) antes de escrever um. [`vow_core.Journal`](../python/vow_core/journal.py) cumpre a maioria delas por você, e [`example_host.py`](../python/example_host.py) traz hosts completos para um reembolso, um pedido, uma assinatura, uma tarefa, uma aprovação, um agente, uma reserva e um estoque.

## Compilando com Bazel

O `vow` também é um módulo Bazel, para as regras do próprio Rattle. O Rattle não está em nenhum registro, então você precisa de uma cópia do repositório dele no commit indicado em `tools/setup.sh`, `3237c1496`, com o compilador em `rattle/build/rattle`. O módulo Bazel do Rattle é a pasta `rattle/` dessa cópia, não a raiz, então é esse o caminho a informar. Depois:

```sh
bazel build //... --override_module=rattle=/path/to/rattle/rattle
```

Isso prova a biblioteca e todos os exemplos, e falha onde uma prova falha, assim como `tools/build.py`. Os programas ficam em `bazel-bin/examples/`, e `bazel-bin/examples/coupon/coupon` responde como `bin/coupon`. Um processo criado com `tools/new.sh` é compilado como `//examples/promo`.

No seu próprio módulo, adicione a dependência de `vow` e diga onde está o Rattle, já que só o seu módulo pode fazer isso:

```python
# MODULE.bazel
bazel_dep(name = "vow", version = "0.2.0")
bazel_dep(name = "rattle")
local_path_override(module_name = "rattle", path = "/path/to/rattle/rattle")
```

Um `git_override` do Rattle em `3237c1496` também funciona, com `strip_prefix = "rattle"`, desde que `--@rattle//bazel:rattle` aponte para um compilador, pois o compilador não está no git.

```python
# BUILD.bazel
load("@rattle//bazel:rules.bzl", "rattle_binary")

rattle_binary(
    name = "promo",
    deps = ["@vow//vow", "@rattle//library/std"],
)
```

A sua compilação verifica de novo as provas do `vow`, assim como as da biblioteca padrão do Rattle. Nada mais muda: `tools/setup.sh`, `tools/build.py` e `./check.sh` funcionam como antes, sem Bazel.

## O que não está provado

- **Que algo bom aconteça.** Quase todas as promessas dizem o que nunca acontece. Um programa que recusasse tudo cumpriria essas. Em geral, só `is` descarta isso, e ele vale tanto quanto o passo da especificação, então leia o passo também.
- **O host.** O núcleo só decide. Os hosts de exemplo são testados, não provados.
- **O que você não prometeu.** Quebre o seu código de propósito, como faz [`test_mutants.py`](../tests/test_mutants.py), e veja se alguma promessa percebe.
- **O texto em volta do núcleo.** `host.rt` tem prova de segurança de memória. Que ele lê e imprime a coisa certa é apenas testado.
- **Rattle.** Você confia no front end, no verificador de provas e no modelo de x86 dela, que [têm falhas conhecidas](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md), e aqui também no compilador pré-compilado e nas provas da biblioteca padrão gravadas nele.

Os exemplos são pequenos de propósito. Os horários são os que o host informa. Um estoque não sabe quem está com o quê, então o seu host confere cada devolução. Um worker que o host desistiu de esperar ainda pode estar trabalhando quando o próximo começa. Um pedido pago em partes vai para uma pessoa, e um período de cobrança que chega depois de outro posterior é abandonado.

## Perguntas frequentes

**Posso usar em produção?** Não para decidir sobre dinheiro de verdade. Você pode rodá-lo ao lado do seu código, comparar os dois e registrar as diferenças.

**É uma ideia nova?** Não. É indução sobre uma máquina de estados, como há muito se faz em TLA+, Dafny, Coq e Lean, e um processo é próximo do [decider](https://equinox-project.github.io/equinox-js/docs/core-concepts/decider) do event sourcing. `vow` empacota isso para que você prove um passo e ganhe um programa.

**Por que o passo é escrito duas vezes?** Uma para executar e outra para ler. A compilação prova que os dois concordam, o que pega descuidos. Ela não pega um erro que esteja nos dois, e é para isso que servem as promessas.

**Preciso saber escrever provas?** Menos do que parece. Nos exemplos, quase todo fato sobre um passo é uma única chamada de tática. O difícil é escolher a promessa e o orçamento certos.

**Por que não só escrever testes?** Faça os dois. Mesmo testes aleatórios conferem só alguns históricos. Uma prova cobre todos, mas só naquilo que você prometeu.

**É rápido?** Uma chamada a partir do Python leva cerca de um milissegundo, quase tudo para iniciar o programa. Cada chamada repete o histórico inteiro, então isso serve para um pedido com dezenas de comandos, e não para um log com milhões.

**O estado pode ter uma lista?** Ainda não, porque estados e comandos precisam ser `Copy`. Use um processo para cada item, como `refund` faz para cada ingresso.

**E macOS, Windows ou ARM?** Rattle só prova programas para Linux x86-64, então você precisa dele para escrever um processo seu. O pacote [`vow-core`](../python/vow_core) também roda no Mac e no Linux ARM. Lá, só a lógica é provada: o compilador comum de Rust gera os programas a partir do mesmo código provado, e que eles respondem o mesmo que os provados é testado. O Windows não é suportado.

**Uma prova falha e não vejo o motivo.** Olhe primeiro os valores na mensagem, pois muitas vezes são um erro real. Se forem impossíveis, falta à prova um fato sobre o estado. Escreva-o em `Valid`, na especificação, como [`job`](../examples/job) faz com `job.tries ≤ job.limit`. Então `stays` precisa de `grind_qf` no lugar de `tt`, e as últimas provas, de `omega` no lugar do seu `tt`. O [guia da própria Rattle para escrever provas](https://github.com/anthropics/rattle/blob/main/skills/rattle/SKILL.md) é uma boa referência.

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `vow/` | A biblioteca: código, especificações, lemas e provas |
| `examples/`, `template/` | Os processos acima e o começo do seu |
| `python/`, `docs/` | O cliente, o diário e os hosts de exemplo, e as regras para o seu |
| `tests/` | Históricos aleatórios contra modelos simples, quedas e corridas, e erros plantados |
| `tools/` | O instalador, a ferramenta de modelos e uma compilação sem Bazel |
| `MODULE.bazel`, `BUILD.bazel` | A mesma compilação [com Bazel](#compilando-com-bazel) |

`./check.sh` prova e testa tudo. `./check.sh --full` também planta erros, e cada um precisa ser recusado.

## Licença

[Apache-2.0](../LICENSE). Este projeto não é oficial e não tem vínculo com a Anthropic.
