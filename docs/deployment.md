# Deploy the health check on Render Free

Today's goal is a public URL ending in `/health` that returns `{"status":"ok"}`. This checks that the web process answers requests. The chat, database and sandbox integration are separate milestones.

## 1. Connect GitHub

1. Open the [Render dashboard](https://dashboard.render.com/) and use a free Hobby workspace. Choose **New → Web Service**. A web service runs Python on a server.
2. Connect GitHub and select [parikhwal291/dellivery-ndr-agent](https://github.com/parikhwal291/dellivery-ndr-agent). If prompted, grant access only to this repository.
3. Follow the [Render web service setup](https://render.com/docs/web-services) with these settings.

| Field | Value |
|---|---|
| Name | `dellivery-ndr-agent` or an available variation |
| Language / runtime | Python 3 |
| Branch | `main` |
| Root directory | Leave blank. Both `main.py` and `requirements.txt` are at the top level. |
| Instance type | **Free** at $0 |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Environment variable | `PYTHON_VERSION` with value `3.13.12` to match the local Python version |
| Health check path | `/health` under Advanced |

The build command installs the packages on Render. The start command runs Uvicorn, the server that loads the `app` object from `main.py`. Paste the command into Render exactly as shown. Render supplies `$PORT`, the network port it uses to reach the app. See [Render's FastAPI guide](https://render.com/docs/deploy-fastapi) and [Python version settings](https://render.com/docs/python-version).

Leave all API keys, the local `.env` file and customer data off Render for this step. The route needs none of them. Skip paid disks, databases and upgrades. If the form shows a charge, stop and check the instance type.

## 2. Deploy and verify

Select **Deploy Web Service** and follow the build logs. When the service is **Live**, copy its actual public HTTPS address from the dashboard. In PowerShell, run the following and paste that address when prompted, without `/health`.

```powershell
$baseUrl = Read-Host "Paste the Render service URL"
$healthUrl = $baseUrl.TrimEnd('/') + '/health'
$response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl
$response.StatusCode
$response.Content
```

Expected output

```text
200
{"status":"ok"}
```

Open the same URL ending in `/health` in a browser too. A 404 at the bare homepage is expected while the app has no homepage. If the service fails to start, check the first error in the logs, the blank root directory and the exact start command. If Render reports a failed [health check](https://render.com/docs/health-checks), verify the path is `/health`.

## 3. Monitor the public URL

In [UptimeRobot Free](https://uptimerobot.com/pricing/), create one **Keyword** monitor. Use the full HTTPS address ending in `/health`, check every five minutes and alert when the keyword `"status":"ok"` is missing. This checks the reply body and can catch a loading page. Confirm the monitor reports **Up** after a check. Never include a key in this URL.

[Render Free](https://render.com/docs/free) can sleep after 15 minutes without inbound traffic. Waking can take about a minute. An external monitor cannot guarantee availability. One continuously running service uses 744 of the workspace's 750 free hours in January. Check the workspace usage regularly. Health checks must stay independent of Neon, the TMS and Gemini.
