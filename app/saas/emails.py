"""Localized platform lifecycle emails for SaaS tenants (Resend/SMTP)."""

from flask import current_app

from app.services.notifications import NotificationError, get_email_channel

_WELCOME = {
    "nl": {
        "subject": "Welkom bij {app_name}",
        "body": (
            "Je atelier “{shop_name}” is klaar.\n\n"
            "Log in op: {login_url}\n"
            "Gebruik je e-mailadres ({owner_email}) of de gebruikersnaam “admin”, "
            "met het wachtwoord dat je bij de registratie hebt gekozen.\n\n"
            "Als je geen proefperiode bent gestart, kun je deze e-mail negeren."
        ),
    },
    "fr": {
        "subject": "Bienvenue chez {app_name}",
        "body": (
            "Votre atelier « {shop_name} » est prêt.\n\n"
            "Connectez-vous ici : {login_url}\n"
            "Utilisez votre adresse e-mail ({owner_email}) ou le nom d’utilisateur "
            "« admin », avec le mot de passe choisi à l’inscription.\n\n"
            "Si vous n’avez pas démarré d’essai, ignorez cet e-mail."
        ),
    },
    "en": {
        "subject": "Welcome to {app_name}",
        "body": (
            "Your store “{shop_name}” is ready.\n\n"
            "Sign in at: {login_url}\n"
            "Use your email ({owner_email}) or the username “admin”, with the "
            "password you chose at signup.\n\n"
            "If you did not start a trial, ignore this email."
        ),
    },
}

_TRIAL_ENDING = {
    "nl": {
        "subject": "Je proefperiode van {app_name} eindigt over 3 dagen",
        "body": (
            "Hallo,\n\n"
            "De proefperiode van “{shop_name}” eindigt op {trial_ends}.\n"
            "Daarna wordt je abonnement ({plan}) automatisch aangerekend, tenzij "
            "je opzegt via Facturatie.\n\n"
            "Facturatie openen: {billing_url}\n"
        ),
    },
    "fr": {
        "subject": "Votre essai {app_name} se termine dans 3 jours",
        "body": (
            "Bonjour,\n\n"
            "L’essai de « {shop_name} » se termine le {trial_ends}.\n"
            "Ensuite, votre abonnement ({plan}) sera facturé automatiquement, "
            "sauf annulation via Facturation.\n\n"
            "Ouvrir la facturation : {billing_url}\n"
        ),
    },
    "en": {
        "subject": "Your {app_name} trial ends in 3 days",
        "body": (
            "Hello,\n\n"
            "The trial for “{shop_name}” ends on {trial_ends}.\n"
            "After that your subscription ({plan}) renews automatically unless "
            "you cancel from Billing.\n\n"
            "Open Billing: {billing_url}\n"
        ),
    },
}

_PAYMENT_FAILED = {
    "nl": {
        "subject": "Betaling mislukt voor {shop_name}",
        "body": (
            "Hallo,\n\n"
            "De betaling voor “{shop_name}” is mislukt. Je atelier blijft "
            "bereikbaar tot {grace_until}. Werk je betaalmethode bij via "
            "Facturatie om vergrendeling te vermijden.\n\n"
            "{billing_url}\n"
        ),
    },
    "fr": {
        "subject": "Échec de paiement pour {shop_name}",
        "body": (
            "Bonjour,\n\n"
            "Le paiement pour « {shop_name} » a échoué. Votre atelier reste "
            "accessible jusqu’au {grace_until}. Mettez à jour votre moyen de "
            "paiement via Facturation pour éviter le verrouillage.\n\n"
            "{billing_url}\n"
        ),
    },
    "en": {
        "subject": "Payment failed for {shop_name}",
        "body": (
            "Hello,\n\n"
            "Payment for “{shop_name}” failed. Your store stays accessible "
            "until {grace_until}. Update your payment method in Billing to "
            "avoid lockout.\n\n"
            "{billing_url}\n"
        ),
    },
}

_LOCKED = {
    "nl": {
        "subject": "{shop_name} is tijdelijk vergrendeld",
        "body": (
            "Hallo,\n\n"
            "“{shop_name}” is vergrendeld na een mislukte betaling. Werk je "
            "betaalmethode bij om opnieuw toegang te krijgen.\n\n"
            "{billing_url}\n"
        ),
    },
    "fr": {
        "subject": "{shop_name} est temporairement verrouillé",
        "body": (
            "Bonjour,\n\n"
            "« {shop_name} » est verrouillé après un échec de paiement. "
            "Mettez à jour votre moyen de paiement pour retrouver l’accès.\n\n"
            "{billing_url}\n"
        ),
    },
    "en": {
        "subject": "{shop_name} is temporarily locked",
        "body": (
            "Hello,\n\n"
            "“{shop_name}” is locked after a failed payment. Update your "
            "payment method to restore access.\n\n"
            "{billing_url}\n"
        ),
    },
}


_SUBSCRIPTION_ENDED = {
    "nl": {
        "subject": "Je abonnement voor {shop_name} is beëindigd",
        "body": (
            "Hallo,\n\n"
            "Het abonnement voor “{shop_name}” is beëindigd en het atelier is "
            "vergrendeld.\n\n"
            "Je gegevens blijven bewaard tot {delete_on}. Tot dan kun je als "
            "beheerder inloggen om je gegevens te exporteren (Instellingen → "
            "Export) of je abonnement opnieuw te activeren. Daarna worden alle "
            "gegevens en foto’s van het atelier definitief verwijderd.\n\n"
            "{billing_url}\n"
        ),
    },
    "fr": {
        "subject": "Votre abonnement pour {shop_name} a pris fin",
        "body": (
            "Bonjour,\n\n"
            "L’abonnement de « {shop_name} » a pris fin et l’atelier est "
            "verrouillé.\n\n"
            "Vos données sont conservées jusqu’au {delete_on}. D’ici là, vous "
            "pouvez vous connecter en tant qu’administrateur pour exporter vos "
            "données (Paramètres → Export) ou réactiver votre abonnement. "
            "Ensuite, toutes les données et photos de l’atelier seront "
            "définitivement supprimées.\n\n"
            "{billing_url}\n"
        ),
    },
    "en": {
        "subject": "Your subscription for {shop_name} has ended",
        "body": (
            "Hello,\n\n"
            "The subscription for “{shop_name}” has ended and the store is "
            "locked.\n\n"
            "Your data is kept until {delete_on}. Until then you can sign in as "
            "an admin to export your data (Settings → Export) or reactivate "
            "your subscription. After that date all store data and photos are "
            "permanently deleted.\n\n"
            "{billing_url}\n"
        ),
    },
}

_DELETION_REMINDER = {
    "nl": {
        "subject": "{shop_name} wordt op {delete_on} definitief verwijderd",
        "body": (
            "Hallo,\n\n"
            "Op {delete_on} worden alle gegevens en foto’s van “{shop_name}” "
            "definitief verwijderd. Exporteer je gegevens of activeer je "
            "abonnement opnieuw vóór die datum als je ze wilt behouden.\n\n"
            "{billing_url}\n"
        ),
    },
    "fr": {
        "subject": "{shop_name} sera définitivement supprimé le {delete_on}",
        "body": (
            "Bonjour,\n\n"
            "Le {delete_on}, toutes les données et photos de « {shop_name} » "
            "seront définitivement supprimées. Exportez vos données ou "
            "réactivez votre abonnement avant cette date pour les conserver.\n\n"
            "{billing_url}\n"
        ),
    },
    "en": {
        "subject": "{shop_name} will be permanently deleted on {delete_on}",
        "body": (
            "Hello,\n\n"
            "On {delete_on} all data and photos of “{shop_name}” will be "
            "permanently deleted. Export your data or reactivate your "
            "subscription before then if you want to keep it.\n\n"
            "{billing_url}\n"
        ),
    },
}


_SUPPORT_FOOTER = {
    "nl": "\n—\nVragen? Mail ons op {support_email}.",
    "fr": "\n—\nDes questions ? Écrivez-nous à {support_email}.",
    "en": "\n—\nQuestions? Email us at {support_email}.",
}


def _lang(tenant):
    lang = (tenant.owner_language or "en").lower()
    if lang not in ("nl", "fr", "en"):
        return "en"
    return lang


def _urls(tenant):
    base = (current_app.config.get("SAAS_BASE_URL") or "").rstrip("/")
    return {
        "login_url": f"{base}/s/{tenant.slug}/auth/login",
        "billing_url": f"{base}/s/{tenant.slug}/billing/",
        "app_name": current_app.config.get("APP_NAME", "Seam(De)Stress"),
        "shop_name": tenant.name,
        "owner_email": tenant.owner_email,
        "plan": tenant.plan,
    }


def _send(tenant, templates, extra=None):
    lang = _lang(tenant)
    tpl = templates[lang]
    ctx = _urls(tenant)
    if extra:
        ctx.update(extra)
    from app.utils.security_text import strip_header_newlines

    safe_ctx = {k: strip_header_newlines(v) if isinstance(v, str) else v for k, v in ctx.items()}
    subject = strip_header_newlines(tpl["subject"].format(**safe_ctx))
    body = tpl["body"].format(**safe_ctx)
    support_email = current_app.config.get("PROVIDER_EMAIL") or ""
    if support_email:
        body += _SUPPORT_FOOTER[lang].format(support_email=support_email)
    try:
        get_email_channel().send(
            to=strip_header_newlines(tenant.owner_email),
            subject=subject,
            body=body,
            sender=(ctx["app_name"], support_email),
        )
        return True
    except NotificationError as exc:
        current_app.logger.warning(
            "Platform email failed for %s: %s", tenant.slug, exc
        )
        return False


def send_welcome_email(tenant):
    return _send(tenant, _WELCOME)


def send_trial_ending_email(tenant, trial_ends_label):
    return _send(tenant, _TRIAL_ENDING, {"trial_ends": trial_ends_label})


def send_payment_failed_email(tenant, grace_until_label):
    return _send(tenant, _PAYMENT_FAILED, {"grace_until": grace_until_label})


def send_locked_email(tenant):
    return _send(tenant, _LOCKED)


def _delete_on(tenant):
    return tenant.data_delete_after.strftime("%d/%m/%Y") if tenant.data_delete_after else "—"


def send_subscription_ended_email(tenant):
    return _send(tenant, _SUBSCRIPTION_ENDED, {"delete_on": _delete_on(tenant)})


def send_deletion_reminder_email(tenant):
    return _send(tenant, _DELETION_REMINDER, {"delete_on": _delete_on(tenant)})
