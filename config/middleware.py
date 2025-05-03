from django.shortcuts import redirect


class AdminLoginRedirectMiddleware:
    """
    Перенаправляет запросы к странице входа админа на пользовательскую страницу входа
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Перед вызовом представления
        if request.path == "/admin/login/":
            return redirect("login")

        response = self.get_response(request)
        # После вызова представления

        return response
