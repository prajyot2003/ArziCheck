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

With Google sign-in on, operators see **Connect Google Sheets** on their list of applications. It needs two more steps from you:

- In Google Auth Platform open **Branding**. Under **App domain** enter the address of your site as the home page, and the same address with `/privacy.html` at the end as the privacy policy. Google doesn't let you publish without them. Press **Save**.
- Open **Audience** and press **Publish app**, so that the status is "In production". While it is "Testing", only the test users you list can connect, and [Google ends their permission after 7 days](https://developers.google.com/identity/protocols/oauth2#expiration).

The app asks for one permission, `drive.file`: it can make a sheet and change that sheet, and can't see the operator's other files. Google counts this as a [non-sensitive permission](https://developers.google.com/workspace/sheets/api/scopes), which needs no review of how the app uses it. `deploy.sh` turns on the Sheets API.

Everything works without Google's brand check. Until you pass it, the permission screen shows the address of your site instead of the name ArziCheck. To pass it:

- In [Search Console](https://search.google.com/search-console) add your site as a **URL prefix**, with the Google account that owns the Cloud project, and choose **HTML tag**. Put the tag in `web/index.html` in place of the one there, release, and press **Verify**. Leave the tag in, or the proof is lost.
- Wait 24 hours, then ask for the check again under **Branding**.

The permission is stored encrypted with a key made from `GOOGLE_CLIENT_SECRET`. If you change that secret, every operator has to connect once more.

## Before a real customer's papers

1. **Switch on Zero Data Retention at Groq.** Groq [doesn't keep requests by default, but may keep some for up to 30 days](https://console.groq.com/docs/your-data) to look into errors or abuse. Open [Data Controls](https://console.groq.com/settings/data-controls) and turn on Zero Data Retention, so that it keeps none.
2. **Check that the nightly job is there.** `gcloud scheduler jobs list --location asia-south1` should show `arzicheck-nightly`. It wakes the server at 00:05 so that old applications are deleted on the right day even when nobody visits. Google gives [3 such jobs free](https://cloud.google.com/scheduler/pricing) for each billing account.
3. **Read the notice aloud once.** The operator reads it to each customer (`web/src/New.tsx`). It is a careful design choice, not legal advice.

A deleted application can still be restored from Neon's own history for 6 hours on the free plan. After that it is gone.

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

- Demo visitors can ask 10 questions a day in total, to the assistant and the certificate chat together. A question to the assistant can take several requests to the model, one to the certificate chat takes one.
- One server at most (`--max-instances 1`), because edits are locked inside one server. That also caps the cost.
- The first visit after a quiet spell takes longer, because the server and the database both go to sleep.
- Reading a photo takes the online server several seconds, and photos are read one at a time. The specimens are read while the app is built, so they open at once.
- Groq's free limits apply to everyone together. Demo visitors share saved readings of the specimens, so they use almost none of it.
- An application is deleted 7 days after its last change or, once it is filed, 7 days after the certificate is due. What should last longer belongs in the Google Sheet.
