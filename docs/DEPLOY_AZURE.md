# Deploy to Azure (about 15 minutes, free for students)

This puts the agent on the internet as an HTTPS API running on **Azure Container Apps**, Microsoft's service for running Docker containers without managing servers.

## 1. Get a free Azure account

1. Go to <https://azure.microsoft.com/free/students> and sign up with your **VCU email**. Azure for Students gives you free credit each year and doesn't need a credit card.
2. When it's done you'll land on the Azure Portal at <https://portal.azure.com>.

## 2. Install the Azure CLI and sign in

- Mac: `brew install azure-cli`
- Windows: `winget install -e --id Microsoft.AzureCLI`

Then:

```bash
az login                                    # opens your browser to sign in
az extension add --name containerapp --upgrade
az provider register --namespace Microsoft.App
az provider register --namespace Microsoft.OperationalInsights
```

## 3. Deploy

Every push to `main` builds the image and publishes it to GitHub Container Registry as `ghcr.io/mazensm/helpdesk-agent:latest`. Azure pulls that image, so nothing has to be built in Azure. Azure for Students subscriptions don't allow building images in Azure Container Registry.

Student subscriptions only allow a few regions. Check yours:

```bash
az policy assignment list --query "[].{policy:displayName, regions:parameters.listOfAllowedLocations.value}" -o json
```

Then deploy to one of them:

```bash
az containerapp up \
  --name helpdesk-agent \
  --resource-group helpdesk-agent-rg \
  --location northcentralus \
  --image ghcr.io/mazensm/helpdesk-agent:latest \
  --ingress external \
  --target-port 8000 \
  --env-vars MODEL_PROVIDER=rule
```

It prints a URL like `https://helpdesk-agent.<something>.northcentralus.azurecontainerapps.io`.

To ship a new version after pushing to `main`:

```bash
az containerapp update -n helpdesk-agent -g helpdesk-agent-rg --image ghcr.io/mazensm/helpdesk-agent:latest
```

## 4. Try it

```bash
URL=https://helpdesk-agent.<something>.northcentralus.azurecontainerapps.io
curl $URL/health
curl -X POST $URL/triage -H 'content-type: application/json' \
  -d '{"text": "My VPN keeps disconnecting. Email me at sam@example.com"}'
```

You can also open `$URL/docs` in a browser to get an interactive page where you can send tickets.

## 5. (Optional) Use a real LLM

To use OpenAI, set two environment variables on the app:

```bash
az containerapp update -n helpdesk-agent -g helpdesk-agent-rg \
  --set-env-vars MODEL_PROVIDER=openai OPENAI_API_KEY=secretref:openai-key \
  --replace-env-vars
az containerapp secret set -n helpdesk-agent -g helpdesk-agent-rg --secrets openai-key=<your key>
```

If your subscription has access to **Azure OpenAI**, use `MODEL_PROVIDER=azure` with `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_DEPLOYMENT` instead.

## 6. Keep costs at zero

Container Apps scale to zero when idle. When you're done showing it off, delete everything with one command:

```bash
az group delete --name helpdesk-agent-rg --yes
```

## Deploying from GitHub instead (optional)

`.github/workflows/deploy-azure.yml` deploys the same way from the Actions tab. Create a service principal and save its JSON output as a repository secret named `AZURE_CREDENTIALS`:

```bash
az ad sp create-for-rbac --name helpdesk-agent-deployer --role contributor \
  --scopes /subscriptions/<subscription-id>/resourceGroups/helpdesk-agent-rg --json-auth
```
