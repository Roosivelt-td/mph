def user_permissions_processor(request):
    user = request.user
    if not user.is_authenticated:
        return {
            'can_add': False,
            'can_change': False,
            'can_delete': False,
            'can_view': False,
        }

    if user.is_superuser:
        return {
            'can_add': True,
            'can_change': True,
            'can_delete': True,
            'can_view': True,
        }

    perms = user.user_permissions.values_list('codename', flat=True)
    can_add = any('add_' in p for p in perms) or user.is_staff
    can_change = any('change_' in p for p in perms) or user.is_staff
    can_delete = any('delete_' in p for p in perms)
    can_view = True # authenticated users can view by default

    return {
        'can_add': can_add,
        'can_change': can_change,
        'can_delete': can_delete,
        'can_view': can_view,
    }
