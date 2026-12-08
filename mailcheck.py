"""Cheap check that a domain can receive email at all (has an MX record).

It cannot prove that one mailbox exists (only sending can), but it catches dead or
mail-less domains before they bounce and hurt your Gmail reputation.
"""
import dns.exception
import dns.resolver

_cache = {}


def has_mail_server(domain):
    domain = (domain or "").strip().lower()
    if not domain:
        return False
    if domain in _cache:
        return _cache[domain]
    try:
        ok = len(dns.resolver.resolve(domain, "MX", lifetime=6)) > 0
    except dns.resolver.NXDOMAIN:
        ok = False                      # the domain doesn't exist
    except dns.resolver.NoAnswer:
        try:                            # no MX: mail may still go to the domain's own A record
            dns.resolver.resolve(domain, "A", lifetime=6)
            ok = True
        except dns.exception.DNSException:
            ok = False
    except dns.exception.DNSException:
        ok = True                       # DNS hiccup: don't block the email over it
    _cache[domain] = ok
    return ok
