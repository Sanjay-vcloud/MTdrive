# Shared Drives

Use a private Telegram broadcast channel to share its indexed files with
people who have their **own** Telegram accounts. Only share a channel whose
entire history and future posts are intended for those members. Keep
`backup_mtdrive` private to yourself.

## Owner

1. Sign in with the Telegram account that created the channel. In **Channels**,
   highlight a registered private storage channel, choose **Sharing** and
   confirm. Public channels, groups and linked discussions are excluded.
2. MTDrive posts `mtdrive_shared.json` to that channel. This includes existing
   indexed files, so there is no need to upload their contents again.
3. Invite the person as a **subscriber** through Telegram. Keep posting and
   administrator permissions restricted to people you trust.
4. On this device, **Publishing here** shows which indexes MTDrive updates
   after uploads, deletions and incoming file changes from personal sync.

Use one publishing device per channel. Other devices signed in as the owner
can use personal sync to send their changes to the publisher. If another
device publishes a new revision, the original publisher stops automatic
updates when it detects the mismatch. Check your personal index before
running `shared enable` again. This also republishes after a failed update.
Failure to publish does not undo a completed file transfer.

## Member

1. Join the private channel in Telegram. In MTDrive, sign in with the same
   account you joined with. You do not need to initialize personal storage.
2. Open **Shared** in the sidebar and choose **Discover**. Highlight the
   channel and use **Connect / open** or Enter. Confirm the first connection.
3. Use **Search**, **Sort**, Space to mark files, and **Download**. Choose
   **Start now** or **Queue**. MTDrive downloads the ordered parts, checks
   sizes and SHA-256 hashes and assembles the file without overwriting an
   existing destination.
4. Use **All drives** to return to the list. **Refresh** checks membership
   and reloads the latest file index. **Disconnect** removes the local
   connection only. Leave the channel in Telegram to end your membership.

Connecting enables shared refresh at interactive startup and approximately
every five minutes while idle, independently of personal Auto sync. The
one-shot CLI uses the last connected index for `shared ls`. Run
`shared refresh` to see changes. Both interfaces recheck membership and
the current index when downloading, including during queue execution.
A missing, changed or inaccessible file leaves the job pending. Reconnect
before retrying or remove the pending job if you no longer need it.

## Privacy and limits

- Each revision is a channel post. Every member can see filenames, file IDs,
  dates, sizes, ordered message IDs and hashes. No personal database, session,
  access hash, captions, queue paths or other channels are published.
- Read-only access is enforced in MTDrive. Telegram permissions still govern
  what people can do outside MTDrive. Trust the channel's administrators.
  Checksums detect corruption but do not prove who wrote the index.
- Choose **Channels → Sharing** again on the publishing device to post a
  disabled marker. This stops MTDrive discovery and downloads when clients
  next check. **Remove the person from the channel in Telegram to revoke
  membership.** Previously downloaded data, old posts and copies can remain.
  A device offline may still show cached names. MTDrive drops the local
  connection on confirmed loss of access.
- Keep index posts intact. The Telegram message ID is the revision. The
  current format accepts indexes up to 16 MiB and requires complete files
  with whole-file and per-part SHA-256 hashes and safe portable filenames.
  Manually posted documents have no MTDrive file records and are excluded.
- Connections and publisher settings are device-local. Reconnect on each
  member device. Shared downloads are ordinary local queue jobs, so their
  job IDs, paths, drive IDs and checksums can appear in your own private
  metadata backup.

See the [CLI commands](cli.md#shared-drives).
