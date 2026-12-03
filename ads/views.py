import requests
import logging
from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny

from .models import AdsClick, PostbackSourceCounter

logger = logging.getLogger(__name__)

# ── Postback receiver URLs per source ──
POSTBACK_URLS = {
    "CLICK_STREAM": "https://trckspb.com/api/v1/events?click_id={click_id}&advertiser_id=13",
    "INFINITE_ADS": "https://infinite1.trackier.co/acquisition?click_id={click_id}&security_token=9d5b2fc4cacad9cc8da5",
    "MOBPLUS": "http://m.mobplus.net/c/p/36d4c4f7cec24a2fb9fdf2cff87e24ab?txid={click_id}",
    "SHINE_DIGITAL": "http://shinedigitalworld.offerstrack.net/advBack.php?click_id={click_id}",
    "GAMEOFADS": "http://gameofads.com/pixel.php?pixel={click_id}&payout=0.25",
    "INGENUITI": "https://Ingenuiti.trackier.co/acquisition?click_id={click_id}&security_token=320ece9c8d027dc48066",
    "VIC": "http://mnoi.online/trackwsp.php?subid={click_id}",
    "BOTHADS": "https://panel.bothads.com/pback.php?pass=mska94sfie20&advid=1964&clickid={click_id}",
    "FOCUS": "http://postback.rustmobi.com/pb/480?click_id={click_id}&payout={payout}",
    "BEATZWAVE": "http://139.59.17.150/bwad/s2s/conv?tid={click_id}",
    "VENDMOB": "http://tracking.ulmob.com/postback?clickid={click_id}",
    "N-SERVE": "http://159.89.163.174/panel/client/backcall/api?cid={click_id}",
    "METCAN": "http://174.138.122.58/p/dQW2AG?c={click_id}&sub={click_id}",
}


# ── Evina checkout URLs (mirrors EVINA_CAMPAIGN_MAP in main views.py) ──
POSTBACK_EVINA_MAP = {
    "goalfest": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/937/goalfest-17c27",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/938/goalfest-17c27-1776",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/939/goalfest-17c27-1777",
    },
    "skillup": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/940/skillup-naija-5c049",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/941/skillup-naija-5c049-1779",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/942/skillup-naija-5c049-1780",
    },
    "naijaiq": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/943/naijaiq-192fc",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/944/naijaiq-192fc-1782",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/945/naijaiq-192fc-1783",
    },
    "mathsolve": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/970/solve-math-8fecb",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/971/solve-math-8fecb-1812",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/972/solve-math-8fecb-1813",
    },
}

EVINA_TRFSRC = "vasnet"


def fire_postback(click: AdsClick):
    """
    Fires the S2S postback to the marketing company.
    Handles per-publisher traffic control logic.
    """
    source = click.source.upper()
    postback_url_template = POSTBACK_URLS.get(source)

    if not postback_url_template:
        print(f"POSTBACK: No postback URL registered for source: {source}")
        return

    # ── PER-PUBLISHER TRAFFIC CONTROL ──
    PUBLISHER_CONTROL = {
        'BEATZWAVE':  [7, 8, 9, 0],  # 60/40
        'FOCUS':      [0],  # 90/10
        'MOBPLUS':    [7, 8, 9, 0],  # 60/40
        'GAMEOFADS':  [7, 8, 9, 0],  # 60/40
        'CLICK_STREAM': [7, 8, 9, 0], # 60/40
        'BOTHADS':    [7, 8, 9, 0],  # 60/40
        'INFINITE_ADS': [7, 8, 9, 0], # 60/40
        'SHINE_DIGITAL': [7, 8, 9, 0], # 60/40
        'VENDMOB': [0], # 90/10
        'N-SERVE': [0], # 90/10
        'METCAN': [0],  # 90/10
    }

    # Default 60/40 if publisher not in map
    suppressed_positions = PUBLISHER_CONTROL.get(source, [6, 7, 8, 9, 0])

    counter_obj, _ = PostbackSourceCounter.objects.get_or_create(source=source)
    counter_obj.counter += 1
    counter_obj.save(update_fields=['counter'])

    position_in_batch = counter_obj.counter % 10
    if position_in_batch in suppressed_positions:
        click.controlled = True
        click.postback_sent = False
        click.postback_response = "controlled"
        click.save(update_fields=['controlled', 'postback_sent', 'postback_response'])
        print(f"POSTBACK CONTROLLED: {click.click_id} suppressed (position {position_in_batch}, source={source})")
        return
    # ── END TRAFFIC CONTROL ──

    # Build the postback URL with real click_id
    postback_url = postback_url_template.format(click_id=click.click_id, payout=click.amount_played)

    try:
        response = requests.get(postback_url, timeout=10)
        status_text = "OK" if response.status_code == 200 else f"HTTP_{response.status_code}"

        click.postback_sent = True
        click.postback_response = status_text
        click.controlled = False
        click.save(update_fields=['postback_sent', 'postback_response', 'controlled'])

        print(f"POSTBACK FIRED: {postback_url} → {status_text}")

    except requests.exceptions.Timeout:
        click.postback_sent = False
        click.postback_response = "timeout"
        click.save(update_fields=['postback_sent', 'postback_response'])
        print(f"POSTBACK TIMEOUT: {postback_url}")

    except requests.exceptions.RequestException as e:
        click.postback_sent = False
        click.postback_response = "failed"
        click.save(update_fields=['postback_sent', 'postback_response'])
        print(f"POSTBACK FAILED: {postback_url} → {str(e)}")


SOURCE_ALIAS_MAP = {
    "TRCKSPB": "CLICK_STREAM",
    }


@api_view(['GET'])
@permission_classes([AllowAny])
def postback_click(request, game_slug, plan):
    """
    Public entry point for all postback campaign links.
    Records the click, then redirects to the correct Evina checkout URL.

    URL: /api/postback/click/<game_slug>/<plan>/
    Example: /api/postback/click/goalfest/daily/?click_id=abc123&source=TRCKSPB
    """
    import uuid as uuid_lib

    game_slug  = game_slug.lower().strip()
    plan       = plan.lower().strip()
    click_id   = request.GET.get('click_id', '')
    raw_source = request.GET.get('source', 'UNKNOWN').upper()
    source     = SOURCE_ALIAS_MAP.get(raw_source, raw_source)

    # Try to get MSISDN from MTN network header injection
    msisdn = (
        request.META.get('HTTP_MSISDN') or
        request.META.get('HTTP_X_MSISDN') or
        request.headers.get('X-MSISDN') or
        request.headers.get('MSISDN') or
        request.GET.get('msisdn') or
        None
    )

    # Validate game and plan
    game_plans = POSTBACK_EVINA_MAP.get(game_slug)
    if not game_plans:
        return JsonResponse({"error": f"Invalid game: {game_slug}"}, status=400)

    base_checkout_url = game_plans.get(plan)
    if not base_checkout_url:
        return JsonResponse({"error": f"Invalid plan: {plan}"}, status=400)

    # If no click_id provided, generate one (fallback)
    if not click_id:
        click_id = f"AUTO_{uuid_lib.uuid4().hex[:12]}"

    # Generate trxId and build Evina checkout URL
    trx_id    = str(uuid_lib.uuid4())
    # Use publisher source as trfsrc, fallback to vasnet for direct visits
    trfsrc = source if source not in ['UNKNOWN'] else EVINA_TRFSRC
    evina_url = f"{base_checkout_url}?trxId={trx_id}&trfsrc={trfsrc}"

    # Record the click
    ads_click = None
    try:
        ads_click, created = AdsClick.objects.get_or_create(
            click_id=click_id,
            defaults={
                'source':       source,
                'game':         game_slug,
                'plan':         plan,
                'game_type':    f"{game_slug.upper()} {plan.upper()} AUTO",
                'evina_trx_id': trx_id,
                'phone_number': msisdn,
            }
        )
        if created:
            print(f"POSTBACK CLICK RECORDED: click_id={click_id}, source={source}, game={game_slug}, plan={plan}, evina_trx_id={trx_id}")
        else:
            # Update evina_trx_id and phone_number on every visit
            ads_click.evina_trx_id = trx_id
            if msisdn and not ads_click.phone_number:
                ads_click.phone_number = msisdn
            ads_click.save(update_fields=['evina_trx_id', 'phone_number'])
            print(f"POSTBACK CLICK DUPLICATE: click_id={click_id}, evina_trx_id updated to {trx_id}")
    except Exception as e:
        print(f"POSTBACK CLICK ERROR: {str(e)}")

    print(f"POSTBACK REDIRECT: {game_slug}/{plan} → {evina_url}")
    return redirect(evina_url)