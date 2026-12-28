# Setting up Google Drive for the site

For the admin, once, about 20 minutes. The site works without Drive; this adds the copy of every
file in a folder the band can open, and lets the site notice what people put there.

The site uses two credentials, because no single one can do both jobs safely:

* **Your permission**, limited to `drive.file`. The site can add files and change the ones it made
  itself. It cannot see anything else in your Drive.
* **A reader**, a service account that may only look, and only at the one folder. With it the site
  sees files that people add or replace.

Files the site adds count against *your* Google storage.

## 1. In the Google Cloud console

Use the project that already has the sign-in client.

1. **APIs & Services, Library**: find **Google Drive API** and press Enable.
2. **Google Auth Platform, Data access**: add the scope `.../auth/drive.file`. It is on the list of
   non-sensitive scopes, so Google does not need to review the app for it.
3. **Google Auth Platform, Audience**: set the publishing status to **In production**. While it is
   on *Testing*, Google withdraws the permission after 7 days, and Drive stops every week.
4. **Clients**, the web client of the site, **Authorised redirect URIs**: add
   `https://<the site>/api/v1/drive/oauth/callback`. Keep the sign-in one that is there.
5. **IAM & Admin, Service accounts**: create one. It needs no roles and no access to the project.
6. Open it, **Keys, Add key, Create new key, JSON**. A file downloads. It is a password: do not
   mail it, do not put it in the repo or in Drive. If Google says that key creation is not allowed,
   an organisation policy blocks it; use a project outside that organisation.

## 2. On the site, page Drive

1. **Connect Google Drive**. Choose the account that should own the files, leave the one permission
   ticked and continue. Within a few minutes there is a folder **Rambass Live** in that Drive.
2. **Upload key**: the JSON file from above. Then delete the downloaded file.
3. **Let the reader see the folder**. The site shares Rambass Live with the reader as Viewer. You can
   also do it by hand in Drive: Share, paste the reader's address, Viewer.
4. **Start the test**, do what it says in Drive, then **Check the result** and **Clean up**.

Instead of uploading it, the key can be placed on the server as
`secrets/drive-service-account.json` in the site's data folder, mode 0600, owned by the user the
site runs as. The site notices it by itself.

## 3. In Drive

Move **Rambass Live** into the folder the band shares. The site knows it by its id, so moving and
renaming it is fine. Then look at Share on Rambass Live: the reader should still be there. People
who should add files need to be Editors.

## What people should know

* Put a file in the folder of its song, or in **Inbox** and say on the site where it belongs.
* Lyrics have to be called `lyrics.srt`. Google documents are not copied.
* A file somebody deletes in Drive stays on the site, which offers to put it back.
* If a file changed on the site and in Drive, both stay as they are until somebody chooses.
* Reaper projects are copied to the site and never changed in Drive.
* The site never deletes a file in Drive. A file removed on the site stays there.
* Song folders are numbered as the set is, and renamed when the running order changes.

## When something is wrong

| the page says | do this |
|---|---|
| Google no longer accepts the site's permission | Connect again, with the same account. If it happens every week, see step 1.3 |
| The Google account is full | Make room or buy storage. The files go up by themselves within the hour |
| The reader cannot see the folder yet | Press *Let the reader see the folder* |
| The Google Drive API is switched off | Step 1.1 |
| The Rambass Live folder was deleted | Take it out of the bin in Drive. If it is gone from there too, connect again: the site makes a new one and fills it |
| Drive was not connected (`wrong_account`) | The folder belongs to another Google account. Choose that one |
| Drive was not connected (`no_scope`) | The permission was not ticked on Google's page. Connect again and tick it |

To end it: **Disconnect** and **Remove key** on the page, delete the key at the service account in
the Google Cloud console, and remove the site under *Third-party access* in your Google account.
Nothing in Drive is deleted by that.
