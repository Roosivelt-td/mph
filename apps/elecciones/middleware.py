from django.shortcuts import redirect

class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        public_paths = ['/login/', '/admin/']

        if not request.user.is_authenticated:
            path = request.path
            is_public = any(path.startswith(p) for p in public_paths) or path.startswith('/static/') or path.startswith('/media/')
            if not is_public:
                return redirect('/login/?next=' + path)

        response = self.get_response(request)
        return response
