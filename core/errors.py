from django.http import JsonResponse

def custom_404(request, exception):
    return JsonResponse({
        "error": "The requested resource was not found.",
        "status_code": 404
    }, status=404)

def custom_500(request):
    return JsonResponse({
        "error": "An internal server error occurred.",
        "status_code": 500
    }, status=500)
