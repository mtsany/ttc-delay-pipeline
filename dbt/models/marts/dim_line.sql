select line_code, line_name, is_subway_line
from {{ ref('subway_lines') }}
