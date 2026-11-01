from django import template

from chat.admin_home import attention_items, sections

register = template.Library()


@register.simple_tag
def admin_home(user):
    return {"attention": attention_items(user), "sections": sections(user)}
