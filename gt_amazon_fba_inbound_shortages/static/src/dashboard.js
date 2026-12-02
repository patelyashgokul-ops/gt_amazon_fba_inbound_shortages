import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

export class FbaDashboard extends Component {
    static template = "gt_amazon_fba_inbound_shortages.Dashboard";
    props = useProps(standardActionServiceProps);
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ data: null, loading: false, error: "", filters: {} });
        this.requestId = 0;
        onWillStart(() => this.refresh());
    }
    async refresh() {
        const request = ++this.requestId;
        this.state.loading = true;
        try {
            const data = await this.orm.call("gt.fba.dashboard", "dashboard_data", [JSON.parse(JSON.stringify(this.state.filters))]);
            if (request === this.requestId) {
                this.state.data = data;
                this.state.error = "";
            }
        } catch (error) {
            if (request === this.requestId) { this.state.error = error.message || "Unable to load dashboard"; }
        } finally {
            if (request === this.requestId) { this.state.loading = false; }
        }
    }
    change(event) {
        const key = event.target.name;
        this.state.filters[key] = event.target.value;
        if (key === "company_id") { this.state.filters.account_id = ""; }
        return this.refresh();
    }
    reset() { this.state.filters = {}; return this.refresh(); }
    async drill(key) {
        const action = await this.orm.call("gt.fba.dashboard", "dashboard_action", [key, JSON.parse(JSON.stringify(this.state.filters))]);
        return this.action.doAction(action);
    }
    open(model, id) { return this.action.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]] }); }
    number(value) { return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value || 0); }
}
registry.category("actions").add("gt_fba_dashboard", FbaDashboard);
