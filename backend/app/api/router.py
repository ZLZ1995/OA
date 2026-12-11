from fastapi import APIRouter, Depends
from app.api.handover_guard import require_ready_assignments

from app.api.v1.archives import router as archives_router
from app.api.v1.auth import router as auth_router
from app.api.v1.contract_reviews import router as contract_reviews_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.desktop_updates import router as desktop_updates_router
from app.api.v1.files import router as files_router
from app.api.v1.health import router as health_router
from app.api.v1.help import router as help_router
from app.api.v1.issue_feedbacks import router as issue_feedbacks_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.oa_agent import router as oa_agent_router
from app.api.v1.print_room import router as print_room_router
from app.api.v1.report_mailing import router as report_mailing_router
from app.api.v1.project_exports import router as project_exports_router
from app.api.v1.project_members import router as project_members_router
from app.api.v1.project_delete_requests import router as project_delete_requests_router
from app.api.v1.project_conflicts import router as project_conflicts_router
from app.api.v1.project_handovers import router as project_handovers_router
from app.api.v1.projects import router as projects_router
from app.api.v1.report_revisions import router as report_revisions_router
from app.api.v1.report_versions import router as report_versions_router
from app.api.v1.reminders import router as reminders_router
from app.api.v1.reviews import router as reviews_router
from app.api.v1.roles import router as roles_router
from app.api.v1.signoff import router as signoff_router
from app.api.v1.users import router as users_router
from app.api.v1.ws_notifications import router as ws_notifications_router
from app.api.v1.work_orders import router as work_orders_router
from app.api.v1.workflow_logs import router as workflow_logs_router
from app.api.v1.workbench import router as workbench_router

api_router = APIRouter()
from app.api.v1.operation_workpapers import router as operation_workpapers_router
api_router.include_router(operation_workpapers_router)
api_router.include_router(health_router)
api_router.include_router(help_router)
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(ws_notifications_router)
api_router.include_router(roles_router)
api_router.include_router(projects_router)
api_router.include_router(project_exports_router)
api_router.include_router(project_members_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(project_delete_requests_router)
api_router.include_router(project_conflicts_router)
api_router.include_router(project_handovers_router)
api_router.include_router(work_orders_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(report_versions_router)
api_router.include_router(report_revisions_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(files_router)
api_router.include_router(contract_reviews_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(reviews_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(signoff_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(print_room_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(report_mailing_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(archives_router, dependencies=[Depends(require_ready_assignments)])
api_router.include_router(issue_feedbacks_router)
api_router.include_router(reminders_router)
api_router.include_router(notifications_router)
api_router.include_router(oa_agent_router)
api_router.include_router(workflow_logs_router)
api_router.include_router(dashboard_router)
api_router.include_router(desktop_updates_router)
api_router.include_router(workbench_router)
