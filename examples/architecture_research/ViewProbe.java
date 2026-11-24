import com.structurizr.Workspace;
import com.structurizr.model.ContainerInstance;
import com.structurizr.view.ElementView;

public class ViewProbe {
    public static void main(String[] args) {
        var workspace = new Workspace("Synthetic q", "Authored architecture");
        var system = workspace.getModel().addSoftwareSystem("Market data");
        var feed = system.addContainer("feed", "", "q");
        var rdb = system.addContainer("rdb", "", "q");
        var publish = feed.addComponent("publish", "", "q");
        var write = rdb.addComponent("write", "", "q");
        feed.uses(rdb, "Declared route");

        var processes = workspace.getViews().createContainerView(system, "processes", "");
        processes.addAllContainers();
        var components = workspace.getViews().createComponentView(rdb, "writer", "");
        components.addAllComponents();
        var processNames = processes.getElements().stream().map(e -> e.getElement().getName()).sorted().toList();
        var scopedNames = components.getElements().stream().map(e -> e.getElement().getName()).toList();
        if (!processNames.equals(java.util.List.of("feed", "rdb")) || processes.getRelationships().size() != 1 ||
                !scopedNames.equals(java.util.List.of(write.getName())) || scopedNames.contains(publish.getName())) {
            throw new AssertionError("Logical views did not match the authored scope");
        }
        var nodeA = workspace.getModel().addDeploymentNode("replica-a");
        var nodeB = workspace.getModel().addDeploymentNode("replica-b");
        var instanceA = nodeA.add(rdb);
        var instanceB = nodeB.add(rdb);
        var deployment = workspace.getViews().createDeploymentView(system, "deployment", "");
        deployment.addAllDeploymentNodes();
        var instances = deployment.getElements().stream().map(ElementView::getElement)
                .filter(ContainerInstance.class::isInstance).map(ContainerInstance.class::cast).toList();
        if (!deployment.getRelationships().isEmpty() || instances.size() != 2 || !instances.containsAll(java.util.List.of(instanceA, instanceB)) ||
                instanceA.getId().equals(instanceB.getId()) || instances.stream().anyMatch(i -> i.getContainer() != rdb)) {
            throw new AssertionError("Deployment instances did not retain their shared logical container");
        }
        System.out.println("{\"containers\":[\"feed\",\"rdb\"],\"logical_relationships\":" +
                processes.getRelationships().size() + ",\"rdb_components\":[\"write\"],\"rdb_instances\":" +
                instances.size() + ",\"deployment_relationships\":" + deployment.getRelationships().size() + "}");
    }
}
