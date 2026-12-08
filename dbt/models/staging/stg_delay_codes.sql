select
    upper(trim(code)) as delay_code,
    trim(description) as description
from {{ ref('delay_codes') }}
