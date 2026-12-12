locals {
  vcn_cidr    = "10.20.0.0/16"
  subnet_cidr = "10.20.1.0/24"
  freeform_tags = {
    Project     = "EnterpriseAssistant"
    Environment = "private-demo"
    ManagedBy   = "Terraform"
  }
}

resource "oci_core_vcn" "demo" {
  compartment_id = var.compartment_id
  display_name   = "enterprise-assistant-demo"
  cidr_blocks    = [local.vcn_cidr]
  dns_label      = "eai"
  freeform_tags  = local.freeform_tags
}

resource "oci_core_internet_gateway" "demo" {
  compartment_id = var.compartment_id
  vcn_id         = oci_core_vcn.demo.id
  display_name   = "enterprise-assistant-demo-igw"
  enabled        = true
  freeform_tags  = local.freeform_tags
}

resource "oci_core_route_table" "demo" {
  compartment_id = var.compartment_id
  vcn_id         = oci_core_vcn.demo.id
  display_name   = "enterprise-assistant-demo-routes"
  freeform_tags  = local.freeform_tags

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.demo.id
  }
}

resource "oci_core_security_list" "demo" {
  compartment_id = var.compartment_id
  vcn_id         = oci_core_vcn.demo.id
  display_name   = "enterprise-assistant-demo-ssh-only"
  freeform_tags  = local.freeform_tags

  ingress_security_rules {
    protocol    = "6"
    source      = var.ssh_source_cidr
    description = "SSH only from the configured client CIDR"

    tcp_options {
      min = 22
      max = 22
    }
  }

  egress_security_rules {
    protocol    = "all"
    destination = "0.0.0.0/0"
    description = "Allow outbound updates and image downloads"
  }
}

resource "oci_core_subnet" "demo" {
  compartment_id             = var.compartment_id
  vcn_id                     = oci_core_vcn.demo.id
  display_name               = "enterprise-assistant-demo-public"
  cidr_block                 = local.subnet_cidr
  route_table_id             = oci_core_route_table.demo.id
  security_list_ids          = [oci_core_security_list.demo.id]
  prohibit_public_ip_on_vnic = false
  dns_label                  = "demo"
  freeform_tags              = local.freeform_tags
}

resource "oci_core_instance" "demo" {
  compartment_id      = var.compartment_id
  availability_domain = var.availability_domain
  display_name        = "enterprise-assistant-private-demo"
  shape               = "VM.Standard.A1.Flex"
  freeform_tags       = local.freeform_tags

  shape_config {
    ocpus         = 2
    memory_in_gbs = 12
  }

  source_details {
    source_type             = "image"
    source_id               = var.instance_image_ocid
    boot_volume_size_in_gbs = 50
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.demo.id
    assign_public_ip = true
    hostname_label   = "eai-demo"
  }

  metadata = {
    ssh_authorized_keys = trimspace(file(pathexpand(var.ssh_public_key_path)))
    user_data = base64encode(templatefile("${path.module}/cloud-init.yaml.tftpl", {
      k3s_version = var.k3s_version
    }))
  }
}
