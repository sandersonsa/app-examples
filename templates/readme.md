# OpenShift Templates — Build e Deploy

Dois templates OpenShift (`template.openshift.io/v1`) para separar o **ciclo de build** (CI) do **deploy da aplicação** em namespaces diferentes:

- [`app-build-template.yaml`](./app-build-template.yaml) — cria `ImageStream` e `BuildConfig` (estratégia `Docker`).
- [`app-deploy-template.yaml`](./app-deploy-template.yaml) — cria `Deployment`, `Service` e `Route` conectados ao `ImageStreamTag` do namespace de build via `image.openshift.io/triggers`.
- [`examples/python-app/`](./examples/python-app/) — aplicação Python (Flask + Gunicorn) pronta para build em OpenShift (UBI 9, não-root, porta `8080`).

> **O que foi corrigido/melhorado nos templates:**
> - `app-build-template.yaml`: adicionados `spec.lookupPolicy.local: true` no `ImageStream`, `contextDir` parametrizável (`CONTEXT_DIR`), `runPolicy: Serial` e limite de histórico de builds.
> - `app-deploy-template.yaml`: uso de `${{REPLICAS}}` e `${{APP_PORT}}` (chaves duplas para gerar **inteiros** em vez de strings), porta nomeada `http` na `Service`/`Route`, `securityContext` compatível com SCC `restricted-v2`, `readinessProbe`/`livenessProbe`, `resources`, `TLS` na `Route` e parâmetros de `STAGE`/`SERVICE_ACCOUNT`.

---

## 1. Inspecionar parâmetros disponíveis

```bash
oc process --parameters -f app-build-template.yaml
oc process --parameters -f app-deploy-template.yaml
```

*(Opcional)* Registrar os templates em um namespace para reutilizá-los por nome:

```bash
oc apply -f app-build-template.yaml -n ci-builds
oc apply -f app-deploy-template.yaml -n ci-builds
# Depois: oc process ci-builds//app-build-template -p ...
```

---

## 2. Exemplo completo 1 — Python (Flask + Gunicorn)

Use a aplicação pronta em [`examples/python-app/`](./examples/python-app/) (ela lê `APP_ENV` e `PORT`, expõe `/` e `/health` e roda sem root na porta `8080`).

### Passo 1: Criar os namespaces

```bash
oc new-project ci-builds
oc new-project app-dev
oc new-project app-prd
```

### Passo 2: Criar os objetos de Build no namespace `ci-builds`

**Opção A — Via repositório Git** (suba a pasta `examples/python-app` para um repositório Git seu e informe a URL):

```bash
oc process -f app-build-template.yaml \
  -p APP_NAME=python-demo \
  -p TEAM_NAME=plataforma \
  -p GIT_URI=https://github.com/<seu-usuario>/<seu-repo>.git \
  -p GIT_REF=main \
  -p CONTEXT_DIR=templates/examples/python-app \
  -p DOCKERFILE_PATH=Dockerfile \
  -p IMAGE_TAG=latest \
  -n ci-builds | oc apply -f -
```

Acompanhar o build disparado automaticamente pelo trigger `ConfigChange`:

```bash
oc logs -f bc/python-demo-build -n ci-builds
oc get is python-demo -n ci-builds
```

**Opção B — Sem Git (Build binário direto da pasta local):**

```bash
# Cria os objetos de build (o primeiro build de Git falhara se usar URL dummy; ajuste para Binary abaixo)
oc process -f app-build-template.yaml \
  -p APP_NAME=python-demo \
  -p GIT_URI=https://github.com/exemplo/placeholder.git \
  -n ci-builds | oc apply -f -

oc patch bc/python-demo-build -n ci-builds \
  --type=json -p='[{"op":"replace","path":"/spec/source","value":{"type":"Binary"}}]'

oc start-build python-demo-build \
  --from-dir=./examples/python-app \
  --follow \
  -n ci-builds
```

### Passo 3: Liberar pull cross-namespace para `app-dev` e `app-prd`

A `ServiceAccount` usada pelo `Deployment` (por padrão `default`) precisa de `system:image-puller` no namespace `ci-builds`:

```bash
oc policy add-role-to-user system:image-puller \
  system:serviceaccount:app-dev:default -n ci-builds

oc policy add-role-to-user system:image-puller \
  system:serviceaccount:app-prd:default -n ci-builds
```

### Passo 4: Deploy em `app-dev` e `app-prd`

**Deploy em DEV (1 réplica, recursos menores):**

```bash
oc process -f app-deploy-template.yaml \
  -p APP_NAME=python-demo \
  -p BUILD_NAMESPACE=ci-builds \
  -p TEAM_NAME=plataforma \
  -p STAGE=dev \
  -p IMAGE_TAG=latest \
  -p REPLICAS=1 \
  -n app-dev | oc apply -f -
```

> **Dica (Route só HTTP em `dev`):** OpenShift `Template` não tem `if/else` nativo como Helm. Se quiser remover o TLS apenas em `dev`, remova o bloco `tls` após aplicar:
> ```bash
> oc patch route python-demo -n app-dev --type=json -p='[{"op":"remove","path":"/spec/tls"}]'
> ```

**Deploy em PRD (3 réplicas, mais CPU/memória, TLS `edge` + `Redirect`):**

```bash
oc process -f app-deploy-template.yaml \
  -p APP_NAME=python-demo \
  -p BUILD_NAMESPACE=ci-builds \
  -p TEAM_NAME=plataforma \
  -p STAGE=prd \
  -p IMAGE_TAG=latest \
  -p REPLICAS=3 \
  -p CPU_REQUEST=200m \
  -p MEMORY_REQUEST=256Mi \
  -p CPU_LIMIT=1 \
  -p MEMORY_LIMIT=512Mi \
  -p TLS_TERMINATION=edge \
  -p INSECURE_EDGE_POLICY=Redirect \
  -n app-prd | oc apply -f -
```

### Passo 5: Verificar e testar a aplicação

```bash
oc get deployment,svc,route,pods -n app-dev -l app=python-demo
oc get route python-demo -n app-dev -o jsonpath='https://{.spec.host}{"\n"}'

# Testar endpoints (troque pela URL exibida acima)
curl -k https://<host-da-route>/
curl -k https://<host-da-route>/health
```

---

## 3. Exemplo 2 — Aplicação PHP (Apache / UBI 9)

Se tiver um projeto PHP com `index.php`, crie um `Dockerfile` na raiz:

```dockerfile
FROM registry.access.redhat.com/ubi9/php-82:latest
COPY --chown=1001:0 . /opt/app-root/src/
EXPOSE 8080
```

Build e deploy com os mesmos templates:

```bash
oc process -f app-build-template.yaml \
  -p APP_NAME=php-portal \
  -p GIT_URI=https://github.com/<seu-usuario>/<repo-php>.git \
  -p GIT_REF=main \
  -p TEAM_NAME=web \
  -n ci-builds | oc apply -f -

oc policy add-role-to-user system:image-puller \
  system:serviceaccount:app-prd:default -n ci-builds

oc process -f app-deploy-template.yaml \
  -p APP_NAME=php-portal \
  -p BUILD_NAMESPACE=ci-builds \
  -p TEAM_NAME=web \
  -p STAGE=prd \
  -p REPLICAS=2 \
  -n app-prd | oc apply -f -
```

---

## 4. Exemplo 3 — Aplicação Java (Quarkus)

Projetos Quarkus já trazem `Dockerfile.jvm` em `src/main/docker/` (basta apontar `DOCKERFILE_PATH`, e `CONTEXT_DIR` se estiver em subpasta):

```bash
oc process -f app-build-template.yaml \
  -p APP_NAME=java-api \
  -p GIT_URI=https://github.com/<seu-usuario>/<repo-quarkus>.git \
  -p GIT_REF=main \
  -p CONTEXT_DIR=backend \
  -p DOCKERFILE_PATH=src/main/docker/Dockerfile.jvm \
  -p IMAGE_TAG=v1 \
  -p TEAM_NAME=backend \
  -n ci-builds | oc apply -f -

oc policy add-role-to-user system:image-puller \
  system:serviceaccount:app-prd:default -n ci-builds

oc process -f app-deploy-template.yaml \
  -p APP_NAME=java-api \
  -p BUILD_NAMESPACE=ci-builds \
  -p TEAM_NAME=backend \
  -p STAGE=prd \
  -p IMAGE_TAG=v1 \
  -p REPLICAS=2 \
  -p APP_PORT=8080 \
  -p MEMORY_REQUEST=256Mi \
  -p MEMORY_LIMIT=768Mi \
  -n app-prd | oc apply -f -
```

*(Para builds Maven dentro do próprio container, use um Dockerfile multi-stage com `maven` no estágio de build e `ubi9/openjdk-21-runtime` no estágio final.)*

---

## 5. Exemplo 4 — Conectando com Banco de Dados (PostgreSQL)

Suba um PostgreSQL no namespace de destino usando o template nativo do OpenShift (`postgresql-persistent`) e injete a string de conexão no `Deployment` criado pelo `app-deploy-template.yaml`:

```bash
# 1. Subir PostgreSQL persistente no app-dev
oc new-app postgresql-persistent \
  -p DATABASE_SERVICE_NAME=postgres-demo \
  -p POSTGRESQL_USER=appuser \
  -p POSTGRESQL_PASSWORD=apppass \
  -p POSTGRESQL_DATABASE=appdb \
  -p VOLUME_CAPACITY=1Gi \
  -n app-dev

# 2. Aguardar o banco ficar pronto
oc rollout status deployment/postgres-demo -n app-dev

# 3. Injetar DATABASE_URL no Deployment (a app Python em examples/python-app
#    exibe db_configured: true ao detectar essa variavel)
oc set env deployment/python-demo \
  DATABASE_URL=postgresql://appuser:apppass@postgres-demo:5432/appdb \
  -n app-dev

# 4. Validar no endpoint
curl -k https://$(oc get route python-demo -n app-dev -o jsonpath='{.spec.host}')/
```

---

## 6. Comandos úteis de manutenção e limpeza

```bash
# Re-executar um build manualmente
oc start-build python-demo-build -n ci-builds --follow

# Validar localmente antes de aplicar (dry-run)
oc process -f app-deploy-template.yaml \
  -p APP_NAME=python-demo \
  -p BUILD_NAMESPACE=ci-builds \
  -n app-dev | oc apply --dry-run=server -f -

# Limpar tudo criado pelos templates
oc delete all -l app=python-demo -n app-dev
oc delete all -l app=python-demo -n app-prd
oc delete all,is -l app=python-demo -n ci-builds
```
