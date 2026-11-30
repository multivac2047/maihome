"""Question numbers the ETL and the API must agree on.

Small file, narrow purpose. A build writes rows keyed by q_num and the API
reads them back by q_num; when the two agree only because both happen to
contain the same literal, a questionnaire edit silently repoints one of them.
This project has already shipped that class of bug once — see
STATED_VS_REVEALED_PAIRS in the API, where two rows pointed at the neighbouring
option and published a count under the wrong heading.

Only numbers that CROSS the component boundary belong here. A q_num used on one
side of the wire is not a contract and should stay where it is used.
"""

from __future__ import annotations

# q6, "Which of the following focus points are applicable improvements for your
# home?". Its options are the only ones in the questionnaire that state a need a
# measure could answer, so it is the question the ETL ranks the advice library
# against (portal_agg.advice_match, portal_agg.advice_need_link) and the one
# /api/insights renders as need cards with an example measure attached.
NEEDS_Q_NUM = 6
