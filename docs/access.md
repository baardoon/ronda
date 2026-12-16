# People and access

In **Settings, Access**. Nothing here is needed to use the application alone.

## Roles

| | Viewer | Operator | Administrator |
|---|---|---|---|
| See hosts, runs, reports and vulnerabilities | Yes | Yes | Yes |
| Search, update, reboot, go back to a snapshot | | Yes | Yes |
| Run approved playbooks | | Yes | Yes |
| Make, change and approve playbooks | | | Yes |
| Update outside the hours of a policy | | | Yes |
| Hosts, keys, policies, schedules, settings, people | | | Yes |

Viewers and operators can be limited to the hosts with some **tags**. The others do not exist for them: neither
in lists and reports, nor in the runs that they share. A run or a schedule that also has hosts of others can
be seen, but only someone who has them all can start or stop it.

To add a person, write a name: you get a link to send them, and they choose their password with it. It works
once, for three days. The same link is used when someone forgets the password. There is always an administrator left
who can enter with a password of this application.

**The second factor can be required** for everyone who enters with a password. Who does not have it sets it up the next time, and
can do nothing else until then. A passkey counts as one.

## The account of the company

With Entra ID, Google, Okta, Keycloak, Authentik or any other service with OpenID Connect:

1. Put the application behind HTTPS with its name, in **Settings, System**.
2. Register it in the service as a *web application*, with the return address that **Settings, Access** shows. It ends in
   `/api/sso/callback`.
3. Write the address of the service, the client ID and its secret.
4. Write who can enter. The first rule that fits counts, and without one nobody enters.

| Service | Address (issuer) | Groups |
|---|---|---|
| Entra ID | `https://login.microsoftonline.com/TENANT/v2.0` | Token configuration, add the claim *groups*. It sends the **identifier** of each group: write that in the rule. App roles also work, with the claim `roles` |
| Google | `https://accounts.google.com` | It does not send them: use addresses, or the domain (`@example.com`) |
| Okta | `https://COMPANY.okta.com` | Add the claim *groups* to the ID token. Additional scope: `groups` |
| Keycloak | `https://HOST/realms/REALM` | Add a mapper *Group Membership* with the claim `groups`, without the full path |
| Authentik | `https://HOST/application/o/APPLICATION/` | They come already in the claim `groups` |

The rules are looked at each time someone enters, and those sessions last 12 hours at most: who leaves the
group stays out then. To put someone out now, disable them in the list.

A rule by address or domain needs that the service says that the address is verified. Entra ID does not say it: use groups there.

An account of the company never takes the place of a user that already existed with the same name. The second
factor is the one of the company.

If the service has a certificate of your own authority, copy the file of that authority with
`docker compose cp authority.pem ronda:/data/authority.pem`, and write in a file `compose.override.yaml`:

```yaml
services:
  ronda:
    environment:
      SSL_CERT_FILE: /data/authority.pem
```

That file replaces the public authorities: if you also use notifications or repositories on the Internet, it has to contain those too.

Without the service, an administrator can still enter with a password.

## Activity

**Settings, Activity** says who did what, when and from which address. It can be filtered and downloaded as CSV.

It can also be sent to a log server (Graylog, Splunk, Wazuh, rsyslog...) with the format of syslog, RFC 5424. With TCP
or TLS, what could not be sent is sent when the server is back. With UDP there is no way to know if it arrived.
