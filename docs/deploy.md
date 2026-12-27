# Putting ArziCheck online

The app runs as one container on Google Cloud Run, with its data in a Postgres database on Neon. `deploy.sh` does the work. You need about 30 minutes the first time.

```
browser  --https-->  Cloud Run: [ Express (public)  ->  Python agent (inside the container only) ]  -->  LLM
                                                              |
                                                              v
                                                       Postgres on Neon
```

## Before the first time

1. **Google Cloud project.** Sign up at [cloud.google.com/free](https://cloud.google.com/free) and create a project. Google asks for a payment method to check who you are. The [free trial](https://cloud.google.com/signup-faqs) gives $300 of credit for 90 days and charges nothing until you upgrade the account yourself.
2. **Neon database.** Sign up at [neon.com](https://neon.com), create a project in the Singapore region (the closest to India), press **Connect** and copy the connection string. The free plan needs no payment method.
3. **LLM key.** The Groq key from your `.env`.

## Deploy

Open [Cloud Shell](https://shell.cloud.google.com), which already has `gcloud` signed in as you, and run:

```bash
gcloud config set project YOUR_PROJECT_ID
git clone https://github.com/prajyot2003/ArziCheck && cd ArziCheck
./deploy.sh
```

It asks for each key once, hides what you type and keeps it in Secret Manager. Press Enter at the Google sign-in questions to leave them for later; the demo works without them. The last line shows the address.

If the first run stops with a permission error, wait two minutes and run it again. Google needs that time to apply new permissions. It carries on from where it was.

## Turn on Google sign-in

Operators sign in with Google, and only addresses on your list get in.

1. In the Google Cloud console open [Google Auth Platform](https://console.cloud.google.com/auth/clients). The first time, give the app a name and choose **External**.
2. Create a client of type **Web application**. As the authorised redirect URI, paste the address that `deploy.sh` prints, which ends in `/api/auth/google/callback`.
3. Run `./deploy.sh` again and paste the client ID, the client secret, your own Google address (it can see the usage page) and the operators' addresses.

To sign in, the app asks Google only for the email address.

## Turn on the Google Sheets register

With Google sign-in on, operators see **Connect Google Sheets** on their list of applications. It needs one more step from you:

- In Google Auth Platform open **Audience** and press **Publish app**, so that the status is "In production". While it is "Testing", only the test users you list can connect, and [Google ends their permission after 7 days](https://developers.google.com/identity/protocols/oauth2#expiration).

The app asks for one permission, `drive.file`: it can make a sheet and change that sheet, and can't see the operator's other files. Google counts this as a [non-sensitive permission](https://developers.google.com/workspace/sheets/api/scopes), which needs no review of how the app uses it. `deploy.sh` turns on the Sheets API.

The permission is stored encrypted with a key made from `GOOGLE_CLIENT_SECRET`. If you change that secret, every operator has to connect once more.

## Afterwards

| To | Run in Cloud Shell |
|---|---|
| Release new code | `git pull && ./deploy.sh` |
| Read the log | `gcloud run services logs read arzicheck --region asia-south1 --limit 50` |
| Change a key or the operator list | `read -rs V; printf '%s' "$V" \| gcloud secrets versions add OPERATOR_EMAILS --data-file=-` then `./deploy.sh` |
| List earlier releases | `gcloud run revisions list --service arzicheck --region asia-south1` |
| Go back to one | `gcloud run services update-traffic arzicheck --region asia-south1 --to-revisions REVISION=100` |
| Follow the newest release again | `gcloud run services update-traffic arzicheck --region asia-south1 --to-latest` |
| Take it offline | `gcloud run services delete arzicheck --region asia-south1` |

When someone reports a problem, ask for the reference on their screen (`req_...`) and search the log for it.

## Limits to know

- Demo visitors can ask the assistant 10 questions a day in total, because one question can take several requests to the model.
- One server at most (`--max-instances 1`), because edits are locked inside one server. That also caps the cost.
- The first visit after a quiet spell takes longer, because the server and the database both go to sleep.
- Groq's free limits apply to everyone together. Demo visitors share saved readings of the specimens, so they use almost none of it.
- Keep it to specimens. Before a real person's documents go in, the app still needs a consent step and automatic deletion.
