"""Notification copy per language. Separate from Flask-Babel's UI-string
catalogs (Milestone 7) since these are long-form, placeholder-driven message
bodies rather than short UI labels."""

NOTIFICATION_TEMPLATES = {
    "order_ready": {
        "nl": {
            "subject": "Uw kledingstuk is klaar - {order_code}",
            "body": (
                "Beste {client_name},\n\n"
                "Goed nieuws! Uw bestelling {order_code} bij {shop_name} is klaar en kan worden opgehaald.\n\n"
                "{portal_line}"
                "Met vriendelijke groeten,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: uw bestelling {order_code} is klaar en kan worden opgehaald.",
        },
        "fr": {
            "subject": "Votre vêtement est prêt - {order_code}",
            "body": (
                "Bonjour {client_name},\n\n"
                "Bonne nouvelle ! Votre commande {order_code} chez {shop_name} est prête et peut être récupérée.\n\n"
                "{portal_line}"
                "Cordialement,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name} : votre commande {order_code} est prête et peut être récupérée.",
        },
        "en": {
            "subject": "Your garment is ready - {order_code}",
            "body": (
                "Hi {client_name},\n\n"
                "Good news! Your order {order_code} at {shop_name} is ready for pickup.\n\n"
                "{portal_line}"
                "Kind regards,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: your order {order_code} is ready for pickup.",
        },
    },
    "intake_confirmation": {
        "nl": {
            "subject": "Bevestiging van uw bestelling {order_code}",
            "body": (
                "Beste {client_name},\n\n"
                "Bedankt! We hebben uw bestelling {order_code} bij {shop_name} ontvangen.\n\n"
                "{portal_line}"
                "Met vriendelijke groeten,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: we hebben uw bestelling {order_code} ontvangen.",
        },
        "fr": {
            "subject": "Confirmation de votre commande {order_code}",
            "body": (
                "Bonjour {client_name},\n\n"
                "Merci ! Nous avons bien reçu votre commande {order_code} chez {shop_name}.\n\n"
                "{portal_line}"
                "Cordialement,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name} : nous avons bien reçu votre commande {order_code}.",
        },
        "en": {
            "subject": "Confirmation of your order {order_code}",
            "body": (
                "Hi {client_name},\n\n"
                "Thank you! We have received your order {order_code} at {shop_name}.\n\n"
                "{portal_line}"
                "Kind regards,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: we have received your order {order_code}.",
        },
    },
    "promised_date_reminder": {
        "nl": {
            "subject": "Herinnering: ophalen {order_code} op {promised_date}",
            "body": (
                "Beste {client_name},\n\n"
                "Een vriendelijke herinnering: uw bestelling {order_code} bij {shop_name} "
                "is beloofd voor {promised_date}.\n\n"
                "{portal_line}"
                "Met vriendelijke groeten,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: herinnering — bestelling {order_code} beloofd voor {promised_date}.",
        },
        "fr": {
            "subject": "Rappel : retrait {order_code} le {promised_date}",
            "body": (
                "Bonjour {client_name},\n\n"
                "Petit rappel : votre commande {order_code} chez {shop_name} "
                "est promise pour le {promised_date}.\n\n"
                "{portal_line}"
                "Cordialement,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name} : rappel — commande {order_code} promise pour le {promised_date}.",
        },
        "en": {
            "subject": "Reminder: pickup {order_code} on {promised_date}",
            "body": (
                "Hi {client_name},\n\n"
                "Friendly reminder: your order {order_code} at {shop_name} "
                "is promised for {promised_date}.\n\n"
                "{portal_line}"
                "Kind regards,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: reminder — order {order_code} promised for {promised_date}.",
        },
    },
    "overdue_chase": {
        "nl": {
            "subject": "Uw bestelling {order_code} wacht op ophaling",
            "body": (
                "Beste {client_name},\n\n"
                "Uw bestelling {order_code} bij {shop_name} was beloofd voor {promised_date} "
                "en wacht nog op ophaling.\n\n"
                "{portal_line}"
                "Met vriendelijke groeten,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: bestelling {order_code} (beloofd {promised_date}) wacht nog op ophaling.",
        },
        "fr": {
            "subject": "Votre commande {order_code} attend d'être récupérée",
            "body": (
                "Bonjour {client_name},\n\n"
                "Votre commande {order_code} chez {shop_name} était promise pour le {promised_date} "
                "et attend encore d'être récupérée.\n\n"
                "{portal_line}"
                "Cordialement,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name} : commande {order_code} (promise le {promised_date}) attend toujours le retrait.",
        },
        "en": {
            "subject": "Your order {order_code} is waiting for pickup",
            "body": (
                "Hi {client_name},\n\n"
                "Your order {order_code} at {shop_name} was promised for {promised_date} "
                "and is still waiting for pickup.\n\n"
                "{portal_line}"
                "Kind regards,\n"
                "{shop_name}"
            ),
            "sms_body": "{shop_name}: order {order_code} (promised {promised_date}) is still waiting for pickup.",
        },
    },
}

PORTAL_LINE = {
    "nl": "Volg uw bestelling hier: {portal_url}\n\n",
    "fr": "Suivez votre commande ici : {portal_url}\n\n",
    "en": "Track your order here: {portal_url}\n\n",
}
