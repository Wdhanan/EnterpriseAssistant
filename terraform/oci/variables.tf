variable "region" {
  description = "OCI region containing the compartment and compute capacity."
  type        = string
}

variable "compartment_id" {
  description = "OCID of the compartment where the demo resources will be created."
  type        = string
}

variable "availability_domain" {
  description = "Availability domain in the selected region."
  type        = string
}

variable "instance_image_ocid" {
  description = "OCID of a supported ARM Ubuntu image in the selected region."
  type        = string
}

variable "ssh_source_cidr" {
  description = "Fixed public IPv4 CIDR allowed to connect to SSH, preferably /32."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.ssh_source_cidr)) && var.ssh_source_cidr != "0.0.0.0/0"
    error_message = "Use a restricted public IPv4 CIDR; opening SSH to 0.0.0.0/0 is not allowed."
  }
}

variable "ssh_public_key_path" {
  description = "Path to the public SSH key authorized on the instance."
  type        = string
}

variable "ssh_user" {
  description = "Default SSH account for the selected Ubuntu image."
  type        = string
  default     = "ubuntu"
}

variable "k3s_version" {
  description = "Pinned K3s release installed by cloud-init."
  type        = string
  default     = "v1.35.5+k3s1"
}
