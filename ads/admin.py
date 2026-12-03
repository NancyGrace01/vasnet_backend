from django.contrib import admin
from import_export import resources
from import_export.admin import ImportExportModelAdmin
from .models import AdsClick, PostbackSourceCounter


class AdsClickResource(resources.ModelResource):
    class Meta:
        model = AdsClick
        fields = (
            'id', 'click_id', 'phone_number', 'converted', 'postback_sent',
            'amount_played', 'amount_paid', 'source', 'game_type',
            'number_of_renewals', 'telco_network', 'postback_response',
            'controlled', 'unsubscribed', 'date_created', 'last_updated'
        )
        export_order = fields


@admin.register(AdsClick)
class AdsClickAdmin(ImportExportModelAdmin):
    resource_class = AdsClickResource
    show_full_result_count = False
    list_per_page = 25
    list_select_related = False
    list_display = (
        'id', 'click_id', 'phone_number', 'converted', 'postback_sent',
        'amount_played', 'amount_paid', 'source', 'game_type',
        'number_of_renewals', 'telco_network', 'postback_response',
        'controlled', 'unsubscribed', 'date_created', 'last_updated'
    )
    list_filter = (
        'source', 'telco_network', 'date_created', 'amount_played',
        'converted', 'game', 'controlled', 'unsubscribed', 'is_new_user'
    )
    search_fields = ('click_id', 'phone_number', 'source')
    date_hierarchy = 'date_created'
    readonly_fields = ('date_created', 'last_updated')
    
    list_display = (
        'id', 'click_id', 'phone_number', 'converted', 'postback_sent',
        'amount_played', 'amount_paid', 'source', 'game_type',
        'number_of_renewals', 'telco_network', 'postback_response',
        'controlled', 'unsubscribed', 'date_created', 'last_updated'
    )


@admin.register(PostbackSourceCounter)
class PostbackSourceCounterAdmin(admin.ModelAdmin):
    list_display = ('source', 'counter', 'last_updated')