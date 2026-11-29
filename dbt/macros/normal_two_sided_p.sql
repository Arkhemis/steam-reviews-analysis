{#- Two-sided p-value of a z-score, under the normal assumption. -#}
{%- macro normal_two_sided_p(z) -%}
    least(1.0, erfc(abs({{ z }}) / sqrt(2)))
{%- endmacro -%}
