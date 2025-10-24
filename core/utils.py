from rest_framework.response import Response

def handle_exception(message, status=400):
    return Response({"error": message}, status=status)
