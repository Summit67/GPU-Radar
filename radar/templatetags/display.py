from decimal import Decimal

from django.template import Library
from django.utils.formats import number_format

register = Library()


@register.filter
def amount(n):
    if n is None:
        return ""
    value = format(Decimal(n), ".8f").rstrip("0").rstrip(".")
    return number_format(Decimal(value), decimal_pos=max(2, len(value.partition(".")[2])))
